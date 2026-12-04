"""Instagram Content Publishing API.

Flow (per Meta docs): create a media container -> wait until its status_code is
FINISHED -> POST media_publish with creation_id. Carousels create one child
container per item first. Single feed videos are published as reels.

Meta fetches media from a public URL, so MediaAsset.public_url must be
reachable from the internet. Stories require a business account.
"""

import logging

import requests
from django.conf import settings

from apps.posts.models import MediaAsset, Post

from .base import (
    AuthError,
    BaseAdapter,
    PermanentError,
    PublishResult,
    RetryableError,
)

log = logging.getLogger(__name__)

TIMEOUT = 30
RATE_LIMIT_CODES = {4, 9, 17, 32, 613}
TOKEN_ERROR_CODE = 190
MAX_POLLS = 40  # ~20 min at 30 s


class InstagramAdapter(BaseAdapter):
    platform = "instagram"
    supported_formats = {Post.Format.FEED, Post.Format.CAROUSEL, Post.Format.REEL, Post.Format.STORY}

    @property
    def base_url(self) -> str:
        # Facebook Login for Business -> graph.facebook.com
        # Business Login for Instagram -> graph.instagram.com
        host = (
            "graph.instagram.com"
            if self.account.extra.get("login_type") == "instagram"
            else "graph.facebook.com"
        )
        return f"https://{host}/{settings.META_GRAPH_VERSION}"

    # ------------------------------------------------------------------ API
    def _call(self, method: str, path: str, **params) -> dict:
        params["access_token"] = self.account.access_token
        url = f"{self.base_url}/{path}"
        try:
            if method == "GET":
                resp = requests.get(url, params=params, timeout=TIMEOUT)
            else:
                resp = requests.post(url, data=params, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise RetryableError(f"Network error: {exc}") from exc

        try:
            body = resp.json()
        except ValueError:
            body = {}

        if resp.status_code >= 500:
            raise RetryableError(f"Instagram {resp.status_code}: {resp.text[:300]}")
        if "error" in body:
            err = body["error"]
            code = err.get("code")
            msg = f"[{code}/{err.get('error_subcode')}] {err.get('message')}"
            if code == TOKEN_ERROR_CODE:
                raise AuthError(msg)
            if code in RATE_LIMIT_CODES or err.get("is_transient"):
                raise RetryableError(msg)
            raise PermanentError(msg)
        if resp.status_code >= 400:
            raise PermanentError(f"Instagram {resp.status_code}: {resp.text[:300]}")
        return body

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

        published = self._call("POST", f"{ig_id}/media_publish", creation_id=state["container_id"])
        media_id = published["id"]
        permalink = ""
        try:
            permalink = self._call("GET", media_id, fields="permalink").get("permalink", "")
        except Exception:  # best effort; the post is already live
            log.warning("Could not fetch permalink for IG media %s", media_id)
        return PublishResult(
            status="published", external_post_id=media_id, external_url=permalink, state=state
        )

    def _create_container(self, target, state) -> str:
        post = target.post
        ig_id = self.account.external_id
        media = self.media_of(post)
        caption = target.caption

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
            )["id"]

        asset = media[0]
        params = self._media_params(asset)
        if post.format == Post.Format.STORY:
            params["media_type"] = "STORIES"
        else:
            params["caption"] = caption
            if asset.kind == MediaAsset.Kind.VIDEO:
                params["media_type"] = "REELS"
                if target.options.get("share_to_feed") is not None:
                    params["share_to_feed"] = str(bool(target.options["share_to_feed"])).lower()
        return self._call("POST", f"{ig_id}/media", **params)["id"]

    @staticmethod
    def _media_params(asset: MediaAsset) -> dict:
        key = "video_url" if asset.kind == MediaAsset.Kind.VIDEO else "image_url"
        return {key: asset.public_url}

    def _container_status(self, container_id: str) -> str:
        return self._call("GET", container_id, fields="status_code").get("status_code", "")
