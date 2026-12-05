"""X (Twitter) posts through the X API v2, with an OAuth 2.0 user token.

Per docs.x.com (checked 2026-12):
- Post:  POST /2/tweets {text, media: {media_ids}, made_with_ai}; scopes
         tweet.write + tweet.read + users.read.
- Media: chunked upload, scope media.write:
           POST /2/media/upload/initialize   JSON {media_type, total_bytes, media_category}
           POST /2/media/upload/{id}/append  multipart {segment_index, media} (<= 8 MB)
           POST /2/media/upload/{id}/finalize
           GET  /2/media/upload?command=STATUS&media_id={id}   (processing_info)
         Alt text: POST /2/media/metadata {id, metadata: {alt_text: {text}}} (<= 1000).
- A post takes up to 4 photos, or 1 GIF, or 1 video. Images <= 5 MB, GIFs
  <= 15 MB. Video length depends on the account (20 min, 125 with Premium);
  X refuses too-long videos when the post is created (403).
- Billing is per request, to the app: a post with a link costs much more,
  so X_ALLOW_LINKS can refuse those.

Retries: uploaded media IDs live in target.state, so a retry or poll resumes
instead of uploading again. A crash after X accepted the post but before we
saved it can't be told apart from a failure; X refuses identical text, which
we report as "maybe already posted".
"""

import logging
import re
import unicodedata

import requests
from django.conf import settings

from apps.accounts.oauth import x as x_oauth
from apps.posts import storage
from apps.posts.models import MediaAsset, Post

from .base import AuthError, BaseAdapter, PermanentError, PublishResult, RetryableError

log = logging.getLogger(__name__)

API = "https://api.x.com/2"
TIMEOUT = 60
MB = 1024 * 1024
SEGMENT = 4 * MB
MAX_IMAGE = 5 * MB
MAX_GIF = 15 * MB
MAX_VIDEO = 512 * MB  # our own cap: uploads run inside a worker
MAX_POLLS = 60
ALT_MAX = 1000
URL_WEIGHT = 23
URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>\"]+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|io|co|me|ly|ai|app|dev|info|biz|xyz|news|shop|store|online|site|lb|ae|sa|eg|qa|kw|bh|om|jo|uk|us|de|fr)\b(?:/[^\s<>\"]*)?")
# twitter-text v3: these ranges weigh 1, everything else 2 (out of 280).
LIGHT = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))


def weighted_length(text: str) -> int:
    """X's character count: links count as 23, most Latin/Arabic characters 1,
    CJK and emoji 2. Close to twitter-text; emoji sequences may count a bit higher."""
    text = unicodedata.normalize("NFC", text or "")
    total, pos = 0, 0
    for m in URL_RE.finditer(text):
        total += _weigh(text[pos:m.start()]) + URL_WEIGHT
        pos = m.end()
    return total + _weigh(text[pos:])


def _weigh(s: str) -> int:
    n = 0
    for ch in s:
        cp = ord(ch)
        if 0xFE00 <= cp <= 0xFE0F or cp == 0x200D:  # variation selectors, ZWJ
            continue
        n += 1 if any(lo <= cp <= hi for lo, hi in LIGHT) else 2
    return n


def has_link(text: str) -> bool:
    return bool(URL_RE.search(text or ""))


def category(asset: MediaAsset) -> str:
    if asset.kind == MediaAsset.Kind.VIDEO:
        return "tweet_video"
    return "tweet_gif" if asset.mime_type == "image/gif" else "tweet_image"


class XAdapter(BaseAdapter):
    platform = "x"
    supported_formats = {Post.Format.FEED, Post.Format.CAROUSEL}

    # ----------------------------------------------------------- validation
    def validate(self, target):
        post = target.post
        if post.format in (Post.Format.STORY, Post.Format.REEL):
            raise PermanentError("X has no stories or reels; post the video as a normal post.")
        super().validate(target)
        media = self.media_of(post)
        text = target.caption or ""
        if not text.strip() and not media:
            raise PermanentError("An X post needs text or media.")
        n = weighted_length(text)
        if n > settings.X_MAX_CHARS:
            raise PermanentError(f"X allows {settings.X_MAX_CHARS} characters; this is {n} "
                                 "(links count as 23). Shorten it or write a version for X.")
        if not settings.X_ALLOW_LINKS and has_link(text):
            raise PermanentError("Links aren't allowed in X posts on this server (each one costs more). "
                                 "Remove the link, or turn off link tracking for X.")
        videos = [m for m in media if m.kind == MediaAsset.Kind.VIDEO]
        gifs = [m for m in media if m.mime_type == "image/gif"]
        if len(media) > 4:
            raise PermanentError("X posts take up to 4 images.")
        if (videos or gifs) and len(media) > 1:
            raise PermanentError("An X post takes 1 video or 1 GIF on its own, or up to 4 images.")
        if post.format == Post.Format.CAROUSEL and (len(media) < 2 or videos):
            raise PermanentError("For X, a carousel is 2 to 4 images.")
        for m in media:
            limit = MAX_VIDEO if m in videos else MAX_GIF if m in gifs else MAX_IMAGE
            if m.size_bytes and m.size_bytes > limit:
                raise PermanentError(f"X takes files up to {limit // MB} MB here; “{m.original_name or 'file'}” is bigger.")
            if m in videos and m.duration_seconds is not None and m.duration_seconds < 0.5:
                raise PermanentError("X videos must be at least half a second long.")

    # ------------------------------------------------------------- http
    def _call(self, method: str, path: str, **kw) -> dict:
        kw.setdefault("timeout", TIMEOUT)
        headers = {"Authorization": f"Bearer {self.account.access_token}", **kw.pop("headers", {})}
        try:
            resp = requests.request(method, f"{API}/{path}", headers=headers, **kw)
        except requests.RequestException as exc:
            raise RetryableError(f"Network error: {exc}") from exc
        body = {}
        if resp.content:
            try:
                body = resp.json()
            except ValueError:
                body = {}
        if resp.status_code < 400:
            return body
        detail = (body.get("detail") or body.get("title")
                  or "; ".join(e.get("message", "") for e in body.get("errors") or [])
                  or resp.text[:300])
        msg = f"X {resp.status_code}: {detail}"
        if resp.status_code == 401:
            raise AuthError(msg)
        if resp.status_code == 429 or resp.status_code >= 500:
            raise RetryableError(msg)
        if resp.status_code == 402 or "credits" in detail.lower():
            # The app's prepaid X credits ran out: not the user's fault.
            raise RetryableError(f"X API credits are used up for this app. {msg}")
        if resp.status_code == 403 and "duplicate" in detail.lower():
            raise PermanentError("X refused this as a duplicate. It may already be posted: "
                                 "check the account before retrying.")
        raise PermanentError(msg)

    # ----------------------------------------------------------- publish
    def publish(self, target) -> PublishResult:
        self.validate(target)
        try:
            x_oauth.refresh_if_needed(self.account)
        except x_oauth.RefreshFailed as exc:
            raise (AuthError if exc.permanent else RetryableError)(str(exc)) from exc

        if not isinstance(target.state, dict):
            target.state = {}
        state = target.state
        if state.get("tweet_id"):
            return self._done(state)

        media = self.media_of(target.post)
        uploads = state.setdefault("media", {})
        fresh = set()
        for asset in media:
            key = str(asset.id)
            if key not in uploads:
                uploads[key] = self._upload(asset)
                fresh.add(key)
        # Just uploaded: wait the time X asked for before the first status check.
        waiting = [k for k, u in uploads.items() if k not in fresh and u.get("state") in ("pending", "in_progress")]
        for k in waiting:
            info = (self._call("GET", "media/upload", params={"command": "STATUS", "media_id": uploads[k]["id"]})
                    .get("data") or {}).get("processing_info") or {}
            uploads[k]["state"] = info.get("state", "succeeded")
            uploads[k]["after"] = int(info.get("check_after_secs") or 5)
        failed = [k for k, u in uploads.items() if u.get("state") == "failed"]
        if failed:
            raise PermanentError("X couldn't process the video or GIF. Try another file format.")
        still = [u for u in uploads.values() if u.get("state") in ("pending", "in_progress")]
        if still:
            state["polls"] = state.get("polls", 0) + 1
            if state["polls"] > MAX_POLLS:
                raise PermanentError("X is still processing the media after a long time.")
            return PublishResult(status="processing", state=state,
                                 retry_in=max(5, min(60, max(u.get("after", 5) for u in still))))

        for asset in media:
            u = uploads[str(asset.id)]
            alt = (getattr(asset, "alt_text", "") or "").strip()
            if alt and asset.kind != MediaAsset.Kind.VIDEO and not u.get("alt"):
                self._call("POST", "media/metadata",
                           json={"id": u["id"], "metadata": {"alt_text": {"text": alt[:ALT_MAX]}}})
                u["alt"] = True

        body: dict = {"text": target.caption or ""}
        if media:
            body["media"] = {"media_ids": [uploads[str(a.id)]["id"] for a in media]}
        if (target.options or {}).get("ai_generated"):
            body["made_with_ai"] = True
        data = self._call("POST", "tweets", json=body).get("data") or {}
        if not data.get("id"):
            raise RetryableError("X accepted the post but returned no ID.")
        state["tweet_id"] = str(data["id"])
        return self._done(state)

    def _done(self, state) -> PublishResult:
        username = (self.account.extra or {}).get("username")
        url = f"https://x.com/{username}/status/{state['tweet_id']}" if username else \
            f"https://x.com/i/web/status/{state['tweet_id']}"
        return PublishResult(status="published", external_post_id=state["tweet_id"], external_url=url, state=state)

    def _upload(self, asset: MediaAsset) -> dict:
        size = asset.size_bytes
        if not size:
            head = storage.head(asset.storage_key) or {}
            size = int(head.get("ContentLength") or 0)
        if not size:
            raise PermanentError(f"The file “{asset.original_name or asset.storage_key}” is empty or missing.")
        init = self._call("POST", "media/upload/initialize", json={
            "media_type": asset.mime_type, "total_bytes": size, "media_category": category(asset),
        }).get("data") or {}
        media_id = init.get("id")
        if not media_id:
            raise RetryableError("X didn't return an upload ID.")
        for i, first in enumerate(range(0, size, SEGMENT)):
            chunk = storage.read_bytes(asset.storage_key, first, min(first + SEGMENT, size) - 1)
            self._call("POST", f"media/upload/{media_id}/append",
                       data={"segment_index": str(i)}, files={"media": ("blob", chunk, "application/octet-stream")})
        fin = self._call("POST", f"media/upload/{media_id}/finalize").get("data") or {}
        info = fin.get("processing_info") or {}
        return {"id": str(media_id), "state": info.get("state", "succeeded"),
                "after": int(info.get("check_after_secs") or 5)}
