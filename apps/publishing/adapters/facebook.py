"""Facebook Page publishing (Graph API, Page access token).

Supported, per Meta's Pages API, Stories API and Reels Publishing API docs:
- feed, no media   -> POST /{page}/feed  (message, optional link)
- feed, one image  -> POST /{page}/photos (url, message)
- carousel         -> upload each image with published=false, then
                      POST /{page}/feed with attached_media (images only)
- story, image     -> /photos published=false, then POST /{page}/photo_stories
- story, video     -> /video_stories start -> rupload (file_url) -> finish
- reel             -> /video_reels start -> rupload (file_url) -> finish,
                      then poll the video status until publishing completes

Not supported yet: a plain (non-reel) feed video. Meta's video post endpoint
needs the Resumable Upload API, so for now videos go out as reels.

Meta downloads media itself: the URL must be public and the host's robots.txt
must allow the facebookexternalhit/1.1 user agent.
"""

import json
import logging

from apps.posts.models import MediaAsset, Post

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .base import BaseAdapter, DeferError, PermanentError, PublishResult
from .meta import MetaGraph

log = logging.getLogger(__name__)

MAX_POLLS = 40  # ~20 min at 30 s


class FacebookPageAdapter(BaseAdapter):
    platform = "facebook"
    supported_formats = {Post.Format.FEED, Post.Format.CAROUSEL, Post.Format.STORY, Post.Format.REEL}

    @property
    def graph(self) -> MetaGraph:
        return MetaGraph(self.account.access_token, label="Facebook")

    @property
    def page_id(self) -> str:
        return self.account.external_id

    # ----------------------------------------------------------- validation
    def validate(self, target):
        super().validate(target)
        post = target.post
        media = self.media_of(post)
        kinds = {m.kind for m in media}

        if post.format == Post.Format.FEED:
            if len(media) > 1:
                raise PermanentError("Use the carousel format for more than one image.")
            if media and media[0].kind == MediaAsset.Kind.VIDEO:
                raise PermanentError("Facebook videos must use the reel format for now.")
            if not media and not (target.caption or target.options.get("link")):
                raise PermanentError("A text post needs a caption or a link.")
        elif post.format == Post.Format.CAROUSEL:
            if len(media) < 2:
                raise PermanentError("A multi-photo post needs at least 2 images.")
            if MediaAsset.Kind.VIDEO in kinds:
                raise PermanentError("Facebook multi-photo posts take images only.")
        elif post.format == Post.Format.STORY:
            if len(media) != 1:
                raise PermanentError("A story takes exactly one image or video.")
            v = media[0]
            if v.kind == MediaAsset.Kind.VIDEO and v.duration_seconds and v.duration_seconds > 60:
                raise PermanentError("Facebook video stories can't be longer than 60 seconds.")
        elif post.format == Post.Format.REEL:
            if len(media) != 1 or media[0].kind != MediaAsset.Kind.VIDEO:
                raise PermanentError("A reel needs exactly one video.")
            d = media[0].duration_seconds
            if d and not 3 <= d <= 90:
                raise PermanentError("Facebook reels must be 3 to 90 seconds long.")

    # -------------------------------------------------------------- publish
    def publish(self, target) -> PublishResult:
        self.validate(target)
        if not isinstance(target.state, dict):
            target.state = {}
        fmt = target.post.format
        media = self.media_of(target.post)

        if fmt == Post.Format.FEED:
            return self._feed(target, media)
        if fmt == Post.Format.CAROUSEL:
            return self._multi_photo(target, media)
        if fmt == Post.Format.REEL and not target.state.get("video_id"):
            self._check_reel_quota(target)
        if fmt == Post.Format.STORY:
            if media[0].kind == MediaAsset.Kind.VIDEO:
                return self._video_story(target, media[0])
            return self._photo_story(target, media[0])
        return self._reel(target, media[0])

    def _feed(self, target, media) -> PublishResult:
        if media:
            res = self.graph.call(
                "POST", f"{self.page_id}/photos",
                url=media[0].public_url, message=target.caption,
            )
            post_id = res.get("post_id") or res["id"]
        else:
            params = {"message": target.caption}
            if target.options.get("link"):
                params["link"] = target.options["link"]
            post_id = self.graph.call("POST", f"{self.page_id}/feed", **params)["id"]
        return self._done(post_id, target.state)

    def _multi_photo(self, target, media) -> PublishResult:
        state = target.state
        photo_ids = state.setdefault("photo_ids", [])
        for asset in media[len(photo_ids):]:
            res = self.graph.call(
                "POST", f"{self.page_id}/photos", url=asset.public_url, published="false"
            )
            photo_ids.append(res["id"])
        params = {"message": target.caption}
        for i, pid in enumerate(photo_ids):
            params[f"attached_media[{i}]"] = json.dumps({"media_fbid": pid})
        post_id = self.graph.call("POST", f"{self.page_id}/feed", **params)["id"]
        return self._done(post_id, state)

    def _photo_story(self, target, asset) -> PublishResult:
        state = target.state
        if not state.get("photo_id"):
            state["photo_id"] = self.graph.call(
                "POST", f"{self.page_id}/photos", url=asset.public_url, published="false"
            )["id"]
        res = self.graph.call("POST", f"{self.page_id}/photo_stories", photo_id=state["photo_id"])
        return PublishResult(status="published", external_post_id=str(res.get("post_id", "")),
                             state=state)

    def _video_story(self, target, asset) -> PublishResult:
        state = target.state
        self._upload_video(f"{self.page_id}/video_stories", asset, state)
        res = self.graph.call(
            "POST", f"{self.page_id}/video_stories",
            video_id=state["video_id"], upload_phase="finish",
        )
        return PublishResult(status="published", external_post_id=str(res.get("post_id", "")),
                             state=state)

    def _reel(self, target, asset) -> PublishResult:
        state = target.state
        if not state.get("finished"):
            self._upload_video(f"{self.page_id}/video_reels", asset, state)
            self.graph.call(
                "POST", f"{self.page_id}/video_reels",
                video_id=state["video_id"], upload_phase="finish",
                video_state="PUBLISHED", description=target.caption,
            )
            state["finished"] = True
            state["polls"] = 0

        status = self.graph.call("GET", state["video_id"], fields="status").get("status", {})
        for phase in ("uploading_phase", "processing_phase", "publishing_phase"):
            info = status.get(phase) or {}
            if info.get("status") == "error":
                err = info.get("errors") or info.get("error") or ""
                raise PermanentError(f"Facebook reel {phase} failed: {err}")
        if (status.get("publishing_phase") or {}).get("status") == "complete":
            url = ""
            try:
                url = self.graph.call("GET", state["video_id"], fields="permalink_url").get(
                    "permalink_url", ""
                )
                if url.startswith("/"):
                    url = "https://www.facebook.com" + url
            except Exception:
                log.warning("Could not fetch permalink for FB reel %s", state["video_id"])
            return PublishResult(status="published", external_post_id=state["video_id"],
                                 external_url=url, state=state)

        state["polls"] = state.get("polls", 0) + 1
        if state["polls"] > MAX_POLLS:
            raise PermanentError("Facebook is still processing the reel after 20 minutes.")
        return PublishResult(status="processing", state=state, retry_in=30)

    # -------------------------------------------------------------- helpers
    def _check_reel_quota(self, target) -> None:
        """Meta caps reels published through the API per Page per 24 h.
        Count our own recent reel publishes and wait instead of failing."""
        from apps.posts.models import PostTarget  # avoid import cycle at module load

        cap = settings.FACEBOOK_REELS_PER_DAY
        since = timezone.now() - timedelta(hours=24)
        recent = list(
            PostTarget.objects.filter(
                account=self.account, post__format=Post.Format.REEL,
                status=PostTarget.Status.PUBLISHED, published_at__gte=since,
            ).exclude(id=target.id).order_by("published_at").values_list("published_at", flat=True)
        )
        if len(recent) >= cap:
            frees_at = recent[len(recent) - cap] + timedelta(hours=24)
            wait = max(int((frees_at - timezone.now()).total_seconds()) + 60, 60)
            raise DeferError(f"Facebook reel limit ({cap} per 24 h) reached for this Page.", wait)

    def _upload_video(self, endpoint: str, asset: MediaAsset, state: dict) -> None:
        if not state.get("video_id"):
            res = self.graph.call("POST", endpoint, upload_phase="start")
            state["video_id"], state["upload_url"] = res["video_id"], res["upload_url"]
        if not state.get("uploaded"):
            self.graph.upload_hosted_file(state["upload_url"], asset.public_url)
            state["uploaded"] = True

    def _done(self, post_id: str, state: dict) -> PublishResult:
        url = ""
        try:
            url = self.graph.call("GET", post_id, fields="permalink_url").get("permalink_url", "")
        except Exception:
            log.warning("Could not fetch permalink for FB post %s", post_id)
        return PublishResult(status="published", external_post_id=post_id, external_url=url,
                             state=state)
