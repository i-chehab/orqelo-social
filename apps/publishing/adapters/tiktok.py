"""TikTok video posting (Content Posting API).

Two modes:
- Inbox (default): POST /v2/post/publish/inbox/video/init/ (scope video.upload).
  The video lands in the creator's TikTok inbox as a draft and they finish
  posting in the app. Works before the API audit.
- Direct post (settings.TIKTOK_DIRECT_POST, scope video.publish):
  POST /v2/post/publish/video/init/ with post_info. Until the app passes
  TikTok's audit, direct posts are private (SELF_ONLY) only.

Upload is FILE_UPLOAD (no domain verification needed, unlike PULL_FROM_URL):
chunks of 5-64 MB sent in order to one upload_url; total_chunk_count is
video_size // chunk_size and the last chunk absorbs the remainder; files under
5 MB go as one chunk. 206 = more chunks needed, 201 = done.
Then poll /v2/post/publish/status/fetch/ until SEND_TO_USER_INBOX (inbox),
PUBLISH_COMPLETE or FAILED.
"""

import logging

import requests
from django.conf import settings

from apps.accounts.oauth import tiktok as tiktok_oauth
from apps.posts import storage
from apps.posts.models import MediaAsset, Post

from .base import AuthError, BaseAdapter, DeferError, PermanentError, PublishResult, RetryableError

log = logging.getLogger(__name__)

API = "https://open.tiktokapis.com/v2/post/publish"
TIMEOUT = 120
MB = 1024 * 1024
CHUNK = 10 * MB
SINGLE_CHUNK_BELOW = 5 * MB
MAX_POLLS = 60
RETRY_CODES = {"rate_limit_exceeded", "internal_error", "spam_risk_too_many_pending_share"}
AUTH_CODES = {"access_token_invalid", "scope_not_authorized"}
# The creator (or the app) can't post right now: try again later, not a failure.
DEFER_CODES = {"spam_risk_too_many_posts": 6 * 3600, "reached_active_user_cap": 3600}
PRIVACY_LEVELS = {"PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY"}


def direct_post_options(options: dict) -> dict:
    """The user's choices for a direct post, as TikTok's UX rules require them:
    interactions are off unless the user turned them on, and commercial content
    is declared explicitly. Older targets stored disable_* flags; keep honouring them."""
    def allowed(name: str) -> bool:
        if f"disable_{name}" in options:
            return not bool(options[f"disable_{name}"])
        return bool(options.get(f"allow_{name}", False))
    return {
        "allow_comment": allowed("comment"),
        "allow_duet": allowed("duet"),
        "allow_stitch": allowed("stitch"),
        "brand_organic": bool(options.get("brand_organic", False)),
        "brand_content": bool(options.get("brand_content", False)),
    }
VIDEO_TYPES = {"video/mp4", "video/quicktime", "video/webm"}
MAX_PHOTOS = 35


def chunk_plan(size: int) -> tuple[int, int]:
    """Return (chunk_size, total_chunk_count) per TikTok's media transfer rules."""
    if size < SINGLE_CHUNK_BELOW:
        return size, 1
    chunk = min(CHUNK, size)
    return chunk, size // chunk


def chunk_range(i: int, chunk: int, count: int, size: int) -> tuple[int, int]:
    first = i * chunk
    last = size - 1 if i == count - 1 else first + chunk - 1
    return first, last


class TikTokAdapter(BaseAdapter):
    platform = "tiktok"
    supported_formats = {Post.Format.REEL, Post.Format.FEED, Post.Format.CAROUSEL}

    @staticmethod
    def is_photo_post(media) -> bool:
        return bool(media) and all(m.kind == MediaAsset.Kind.IMAGE for m in media)

    def validate(self, target):
        super().validate(target)
        if settings.TIKTOK_DIRECT_POST:
            self.validate_direct_post(target)
        media = self.media_of(target.post)
        if self.is_photo_post(media):
            if target.post.format == Post.Format.REEL:
                raise PermanentError("A TikTok reel needs a video.")
            if not settings.TIKTOK_PHOTOS:
                raise PermanentError(
                    "TikTok photo posts need the media domain verified with TikTok "
                    "(then set TIKTOK_PHOTOS=true)."
                )
            if len(media) > MAX_PHOTOS:
                raise PermanentError(f"TikTok photo posts take up to {MAX_PHOTOS} images.")
            return
        if target.post.format == Post.Format.CAROUSEL:
            raise PermanentError("TikTok carousels take images only.")
        if len(media) != 1 or media[0].kind != MediaAsset.Kind.VIDEO:
            raise PermanentError("TikTok needs one video, or images for a photo post.")
        if media[0].mime_type not in VIDEO_TYPES:
            raise PermanentError("TikTok accepts mp4, mov or webm.")
        if not media[0].size_bytes:
            raise PermanentError("Video size unknown; re-upload the media.")

    def validate_direct_post(self, target):
        """Choices TikTok requires the user to make; checked when scheduling."""
        opts = target.options or {}
        privacy = opts.get("privacy_level")
        if privacy not in PRIVACY_LEVELS:
            raise PermanentError("Choose who can view the TikTok post.")
        if opts.get("commercial") and not (opts.get("brand_organic") or opts.get("brand_content")):
            raise PermanentError(
                "You need to indicate if your content promotes yourself, a third party, or both.")
        if opts.get("brand_content") and privacy == "SELF_ONLY":
            raise PermanentError("Branded content visibility cannot be set to private.")

    # ---------------------------------------------------------------- http
    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.account.access_token}",
                "Content-Type": "application/json; charset=UTF-8"}

    def _call(self, path: str, body: dict) -> dict:
        try:
            resp = requests.post(f"{API}/{path}", json=body, headers=self._headers(),
                                 timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise RetryableError(f"Network error: {exc}") from exc
        try:
            payload = resp.json()
        except ValueError:
            payload = {}
        err = payload.get("error") or {}
        code = err.get("code", "")
        if resp.status_code < 400 and code in ("", "ok"):
            return payload.get("data") or {}
        msg = f"TikTok {resp.status_code} {code}: {err.get('message') or resp.text[:300]}"
        if resp.status_code == 401 or code in AUTH_CODES:
            raise AuthError(msg)
        if code in DEFER_CODES:
            raise DeferError(msg, DEFER_CODES[code])
        if resp.status_code == 429 or resp.status_code >= 500 or code in RETRY_CODES:
            raise RetryableError(msg)
        raise PermanentError(msg)

    # ------------------------------------------------------------- publish
    def publish(self, target) -> PublishResult:
        self.validate(target)
        try:
            tiktok_oauth.refresh_if_needed(self.account)
        except tiktok_oauth.RefreshFailed as exc:
            raise (AuthError if exc.permanent else RetryableError)(str(exc)) from exc

        if not isinstance(target.state, dict):
            target.state = {}
        state = target.state
        media = self.media_of(target.post)
        if self.is_photo_post(media):
            if not state.get("publish_id"):
                self._init_photos(target, media, state)
                state["polls"] = 0
            return self._poll(state)
        asset = media[0]

        if not state.get("uploaded"):
            if not state.get("publish_id"):
                self._init(target, asset, state)
            self._upload(asset, state)
            state["uploaded"] = True
            state["polls"] = 0

        return self._poll(state)

    def _init(self, target, asset, state):
        size = asset.size_bytes
        chunk, count = chunk_plan(size)
        source = {"source": "FILE_UPLOAD", "video_size": size,
                  "chunk_size": chunk, "total_chunk_count": count}
        if settings.TIKTOK_DIRECT_POST:
            info = self._creator_info(target, video=asset)
            opts = direct_post_options(target.options or {})
            data = self._call("video/init/", {
                "post_info": {
                    "title": (target.caption or "")[:2200],
                    "privacy_level": target.options["privacy_level"],
                    "disable_comment": not opts["allow_comment"] or bool(info.get("comment_disabled")),
                    "disable_duet": not opts["allow_duet"] or bool(info.get("duet_disabled")),
                    "disable_stitch": not opts["allow_stitch"] or bool(info.get("stitch_disabled")),
                    "brand_organic_toggle": opts["brand_organic"],
                    "brand_content_toggle": opts["brand_content"],
                    "is_aigc": bool((target.options or {}).get("ai_generated", False)),
                },
                "source_info": source,
            })
        else:
            data = self._call("inbox/video/init/", {"source_info": source})
        state.update(publish_id=data["publish_id"], upload_url=data["upload_url"],
                     chunk=chunk, count=count, next_chunk=0)

    def _init_photos(self, target, media, state):
        """Photos can only be pulled by TikTok from a URL on a verified domain."""
        caption = target.caption or ""
        post_info = {
            "title": (target.options.get("title") or caption.split("\n", 1)[0])[:90],
            "description": caption[:4000],
        }
        if settings.TIKTOK_DIRECT_POST:
            info = self._creator_info(target)
            opts = direct_post_options(target.options or {})
            post_info.update(
                privacy_level=target.options["privacy_level"],
                disable_comment=not opts["allow_comment"] or bool(info.get("comment_disabled")),
                auto_add_music=bool(target.options.get("auto_add_music", True)),
                brand_organic_toggle=opts["brand_organic"],
                brand_content_toggle=opts["brand_content"],
            )
        extra = {}
        if settings.TIKTOK_DIRECT_POST and (target.options or {}).get("ai_generated"):
            extra["is_aigc"] = True  # photos: top-level, not in post_info
        data = self._call("content/init/", {
            **extra,
            "media_type": "PHOTO",
            "post_mode": "DIRECT_POST" if settings.TIKTOK_DIRECT_POST else "MEDIA_UPLOAD",
            "post_info": post_info,
            "source_info": {
                "source": "PULL_FROM_URL",
                "photo_images": [m.public_url for m in media],
                "photo_cover_index": 0,
            },
        })
        state["publish_id"] = data["publish_id"]
        state["uploaded"] = True

    def creator_info(self) -> dict:
        """What TikTok says this creator can do right now (needs video.publish)."""
        return self._call("creator_info/query/", {})

    def _creator_info(self, target, video=None) -> dict:
        """Re-check the user's choices against the creator's current settings
        just before posting: they may have changed since scheduling."""
        self.validate_direct_post(target)
        info = self.creator_info()
        allowed = info.get("privacy_level_options") or []
        wanted = target.options["privacy_level"]
        if wanted not in allowed:
            raise PermanentError(
                f"TikTok privacy '{wanted}' isn't available for this account now; options: {allowed}")
        limit = info.get("max_video_post_duration_sec")
        if video is not None and limit and video.duration_seconds and video.duration_seconds > limit:
            raise PermanentError(
                f"This TikTok account can post videos up to {limit} seconds; "
                f"this one is {round(video.duration_seconds)}.")
        return info

    def _upload(self, asset, state):
        size, chunk, count = asset.size_bytes, state["chunk"], state["count"]
        for i in range(state["next_chunk"], count):
            first, last = chunk_range(i, chunk, count, size)
            data = storage.read_bytes(asset.storage_key, first, last)
            try:
                resp = requests.put(state["upload_url"], data=data, headers={
                    "Content-Type": asset.mime_type,
                    "Content-Length": str(len(data)),
                    "Content-Range": f"bytes {first}-{last}/{size}",
                }, timeout=TIMEOUT)
            except requests.RequestException as exc:
                raise RetryableError(f"Upload interrupted: {exc}") from exc
            if resp.status_code in (403, 404):
                # upload_url expired or the task is gone: start a new upload
                for k in ("publish_id", "upload_url", "next_chunk"):
                    state.pop(k, None)
                raise RetryableError(f"TikTok upload URL no longer valid ({resp.status_code}).")
            if resp.status_code >= 500:
                raise RetryableError(f"TikTok upload {resp.status_code}; retrying chunk {i}.")
            if resp.status_code not in (200, 201, 206):
                raise PermanentError(f"TikTok upload {resp.status_code}: {resp.text[:300]}")
            state["next_chunk"] = i + 1

    def _poll(self, state) -> PublishResult:
        data = self._call("status/fetch/", {"publish_id": state["publish_id"]})
        status = data.get("status")
        if status == "SEND_TO_USER_INBOX":
            return PublishResult(status="inbox", external_post_id=state["publish_id"], state=state)
        if status == "PUBLISH_COMPLETE":
            ids = data.get("publicaly_available_post_id") or []  # spelled so in TikTok's API
            return PublishResult(status="published",
                                 external_post_id=str(ids[0]) if ids else state["publish_id"],
                                 state=state)
        if status == "FAILED":
            raise PermanentError(f"TikTok processing failed: {data.get('fail_reason', 'unknown')}")
        state["polls"] = state.get("polls", 0) + 1
        if state["polls"] > MAX_POLLS:
            raise PermanentError("TikTok is still processing the video after 30 minutes.")
        return PublishResult(status="processing", state=state, retry_in=30)
