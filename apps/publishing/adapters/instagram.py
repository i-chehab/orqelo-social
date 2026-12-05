"""Instagram Content Publishing API.

Flow (per Meta docs): create a media container -> wait until its status_code is
FINISHED -> POST media_publish with creation_id. Carousels create one child
container per item first. Single feed videos are published as reels.

Meta fetches media from a public URL, so MediaAsset.public_url must be
reachable from the internet. Stories require a business account.
"""

import logging

from django.conf import settings

from apps.posts.models import MediaAsset, Post

from .base import BaseAdapter, PermanentError, PublishResult, RetryableError
from .meta import MetaGraph, graph_url

log = logging.getLogger(__name__)

MAX_COMMENT = 2200  # same as captions
MAX_POLLS = 40  # ~20 min at 30 s


class InstagramAdapter(BaseAdapter):
    platform = "instagram"
    supported_formats = {Post.Format.FEED, Post.Format.CAROUSEL, Post.Format.REEL, Post.Format.STORY}

    @property
    def host(self) -> str:
        # Facebook Login for Business -> graph.facebook.com
        # Business Login for Instagram -> graph.instagram.com
        if self.account.extra.get("login_type") == "instagram":
            return "graph.instagram.com"
        return "graph.facebook.com"

    @property
    def base_url(self) -> str:
        return graph_url(self.host)

    def _call(self, method: str, path: str, **params) -> dict:
        return MetaGraph(self.account.access_token, self.host, "Instagram").call(
            method, path, **params
        )

    # ----------------------------------------------------------- validation
    def validate(self, target):
        super().validate(target)
        post = target.post
        media = self.media_of(post)
        if not media:
            raise PermanentError("Instagram needs at least one image or video.")
        if post.format == Post.Format.CAROUSEL and not 2 <= len(media) <= 10:
            raise PermanentError("Instagram carousels take 2 to 10 items.")
        if post.format in (Post.Format.REEL,) and media[0].kind != MediaAsset.Kind.VIDEO:
            raise PermanentError("Reels need a video.")
        if post.format in (Post.Format.FEED, Post.Format.REEL, Post.Format.STORY) and len(media) > 1:
            raise PermanentError("Use the carousel format for more than one item.")
        for asset in media:
            self._check_specs(post.format, asset)
        comment = (target.options or {}).get("first_comment")
        if comment:
            if not settings.INSTAGRAM_FIRST_COMMENT:
                raise PermanentError("First comments aren't turned on for this server.")
            if not isinstance(comment, str) or len(comment) > MAX_COMMENT:
                raise PermanentError(f"The first comment can be up to {MAX_COMMENT} characters.")
            if post.format == Post.Format.STORY:
                raise PermanentError("Stories can't have comments.")
        cover = (target.options or {}).get("cover_ms")
        if cover is not None:
            if not isinstance(cover, int) or isinstance(cover, bool) or cover < 0:
                raise PermanentError("The cover frame must be a time in milliseconds.")
            d = media[0].duration_seconds if media else None
            if d and cover > d * 1000:
                raise PermanentError("The cover frame is after the end of the video.")

    # Meta's IG media reference (Dec 2026). Checked only when the value is known.
    IMAGE_RATIO = (4 / 5, 1.91)            # feed and carousel images
    VIDEO_LIMITS = {                       # format: (min s, max s, max bytes)
        Post.Format.REEL: (3, 15 * 60, 300 * 1024 * 1024),
        Post.Format.FEED: (3, 15 * 60, 300 * 1024 * 1024),   # single videos post as reels
        Post.Format.STORY: (3, 60, 100 * 1024 * 1024),
    }

    def _check_specs(self, fmt, asset: MediaAsset) -> None:
        if asset.kind == MediaAsset.Kind.IMAGE:
            if asset.mime_type != "image/jpeg":
                raise PermanentError("Instagram only accepts JPEG images. Save the image as JPEG and upload it again.")
            if fmt in (Post.Format.FEED, Post.Format.CAROUSEL) and asset.width and asset.height:
                lo, hi = self.IMAGE_RATIO
                if not lo - 0.005 <= asset.width / asset.height <= hi + 0.005:
                    raise PermanentError(
                        f"Instagram images must be between 4:5 (portrait) and 1.91:1 (landscape); "
                        f"this one is {asset.width}×{asset.height}. Crop it or post it as a story.")
            return
        limits = self.VIDEO_LIMITS.get(fmt)
        if not limits:
            return
        lo, hi, max_bytes = limits
        d = asset.duration_seconds
        if d and not lo <= d <= hi:
            label = "Instagram stories" if fmt == Post.Format.STORY else "Instagram reels"
            span = "60 seconds" if hi == 60 else "15 minutes"
            raise PermanentError(f"{label} must be 3 seconds to {span} long; this video is {round(d)} s.")
        if asset.size_bytes and asset.size_bytes > max_bytes:
            raise PermanentError(f"Instagram takes videos up to {max_bytes // (1024 * 1024)} MB for this format.")

    # -------------------------------------------------------------- publish
    def publish(self, target) -> PublishResult:
        self.validate(target)
        # Mutate target.state in place so the task saves progress even when we raise.
        if not isinstance(target.state, dict):
            target.state = {}
        state = target.state
        ig_id = self.account.external_id

        if not state.get("container_id"):
            state["container_id"] = self._create_container(target, state)
            state["polls"] = 0

        status = self._container_status(state["container_id"])
        if status == "IN_PROGRESS":
            state["polls"] = state.get("polls", 0) + 1
            if state["polls"] > MAX_POLLS:
                raise PermanentError("Instagram is still processing the media after 20 minutes.")
            return PublishResult(status="processing", state=state, retry_in=30)
        if status == "EXPIRED":
            # Containers expire if not published in time; start over next run.
            state.clear()
            raise RetryableError("Container expired before publishing.")
        if status == "ERROR":
            raise PermanentError("Instagram rejected the media (container status ERROR).")
        if status not in ("FINISHED", "PUBLISHED"):
            raise RetryableError(f"Unexpected container status: {status}")

        if not state.get("media_id"):
            published = self._call("POST", f"{ig_id}/media_publish", creation_id=state["container_id"])
            state["media_id"] = published["id"]
        media_id = state["media_id"]
        permalink = ""
        try:
            permalink = self._call("GET", media_id, fields="permalink").get("permalink", "")
        except Exception:  # best effort; the post is already live
            log.warning("Could not fetch permalink for IG media %s", media_id)
        note = self._first_comment(target, state, media_id)
        return PublishResult(
            status="published", external_post_id=media_id, external_url=permalink, state=state, note=note
        )

    def _first_comment(self, target, state, media_id) -> str:
        """Post the first comment once. Never fails the publish: the post is
        live; a problem is returned as a note for the timeline."""
        text = (target.options or {}).get("first_comment") or ""
        if not text or not settings.INSTAGRAM_FIRST_COMMENT or state.get("comment_id"):
            return ""
        try:
            state["comment_id"] = self._call("POST", f"{media_id}/comments", message=text)["id"]
            return ""
        except Exception as exc:
            state["comment_error"] = str(exc)[:300]
            log.warning("First comment failed on IG media %s: %s", media_id, exc)
            return f"The post is live, but the first comment wasn't added: {str(exc)[:200]}"

    def _create_container(self, target, state) -> str:
        post = target.post
        ig_id = self.account.external_id
        media = self.media_of(post)
        caption = target.caption

        # AI info label (Instagram changelog, June 2026): set at container creation;
        # for carousels on the parent container only.
        ai = {"is_ai_generated": "true"} if target.options.get("ai_generated") else {}

        if post.format == Post.Format.CAROUSEL:
            children = state.get("children") or []
            for asset in media[len(children):]:
                params = {"is_carousel_item": "true", **self._media_params(asset)}
                if asset.kind == MediaAsset.Kind.VIDEO:
                    params["media_type"] = "VIDEO"
                children.append(self._call("POST", f"{ig_id}/media", **params)["id"])
                state["children"] = children
            return self._call(
                "POST",
                f"{ig_id}/media",
                media_type="CAROUSEL",
                children=",".join(children),
                caption=caption,
                **ai,
            )["id"]

        asset = media[0]
        params = {**self._media_params(asset, story=post.format == Post.Format.STORY), **ai}
        if post.format == Post.Format.STORY:
            params["media_type"] = "STORIES"
        else:
            params["caption"] = caption
            if asset.kind == MediaAsset.Kind.VIDEO:
                params["media_type"] = "REELS"
                # Cover frame, in ms from the start (Meta: thumb_offset, default 0)
                cover = target.options.get("cover_ms")
                if isinstance(cover, int) and not isinstance(cover, bool) and cover > 0:
                    params["thumb_offset"] = str(cover)
                if target.options.get("share_to_feed") is not None:
                    params["share_to_feed"] = str(bool(target.options["share_to_feed"])).lower()
        return self._call("POST", f"{ig_id}/media", **params)["id"]

    @staticmethod
    def _media_params(asset: MediaAsset, story: bool = False) -> dict:
        if asset.kind == MediaAsset.Kind.VIDEO:
            return {"video_url": asset.public_url}
        params = {"image_url": asset.public_url}
        # alt_text: feed and carousel images only (Meta: not reels or stories)
        if not story and getattr(asset, "alt_text", ""):
            params["alt_text"] = asset.alt_text
        return params

    def _container_status(self, container_id: str) -> str:
        return self._call("GET", container_id, fields="status_code").get("status_code", "")
