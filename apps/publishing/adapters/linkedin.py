"""LinkedIn member posts (Posts API + Images API + Videos API).

Per LinkedIn's Community Management docs:
- POST /rest/posts, post URN returned in the x-restli-id header.
- Images: POST /rest/images?action=initializeUpload -> upload bytes to uploadUrl.
- Videos: POST /rest/videos?action=initializeUpload -> PUT each part to its
  uploadUrl, collect ETags in order -> action=finalizeUpload.
- Multi-image posts: content.multiImage (organic, non-sponsored).

A token with only w_member_social can't GET /rest/images, so we don't poll
media status. Instead we try to create the post, and if LinkedIn says the
asset is still uploading/processing we come back in 30 s.

Scope: personal profiles only. Company pages need w_organization_social,
which LinkedIn grants through a separate product review.
"""

import logging

import requests
from django.conf import settings
from django.utils import timezone

from apps.posts import storage
from apps.posts.models import MediaAsset, Post

from .base import AuthError, BaseAdapter, PermanentError, PublishResult, RetryableError, check_link

log = logging.getLogger(__name__)

API = "https://api.linkedin.com/rest"
TIMEOUT = 60
MAX_VIDEO_BYTES = 500 * 1024 * 1024
MAX_POLLS = 40
NOT_READY_MARKERS = ("WAITING_UPLOAD", "PROCESSING")


class LinkedInClient:
    def __init__(self, token: str):
        self.token = token

    def headers(self, json_body=True) -> dict:
        h = {
            "Authorization": f"Bearer {self.token}",
            "Linkedin-Version": settings.LINKEDIN_API_VERSION,
            "X-Restli-Protocol-Version": "2.0.0",
        }
        if json_body:
            h["Content-Type"] = "application/json"
        return h

    def post(self, path: str, body: dict) -> requests.Response:
        try:
            resp = requests.post(f"{API}/{path}", json=body, headers=self.headers(),
                                 timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise RetryableError(f"Network error: {exc}") from exc
        check(resp)
        return resp

    def put_bytes(self, url: str, data: bytes) -> requests.Response:
        h = self.headers(json_body=False)
        h["Content-Type"] = "application/octet-stream"
        try:
            resp = requests.put(url, data=data, headers=h, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise RetryableError(f"Network error during upload: {exc}") from exc
        check(resp, "LinkedIn upload")
        return resp


def check(resp: requests.Response, label: str = "LinkedIn") -> None:
    if resp.status_code < 400:
        return
    text = resp.text[:500]
    if resp.status_code == 401:
        raise AuthError(f"{label} 401: {text}")
    if resp.status_code == 429 or resp.status_code >= 500:
        raise RetryableError(f"{label} {resp.status_code}: {text}")
    raise PermanentError(f"{label} {resp.status_code}: {text}")


class LinkedInAdapter(BaseAdapter):
    platform = "linkedin"
    supported_formats = {Post.Format.FEED, Post.Format.CAROUSEL}

    @property
    def client(self) -> LinkedInClient:
        return LinkedInClient(self.account.access_token)

    @property
    def author(self) -> str:
        return self.account.external_id  # urn:li:person:{sub}

    # ----------------------------------------------------------- validation
    def validate(self, target):
        if target.post.format in (Post.Format.STORY, Post.Format.REEL):
            raise PermanentError("LinkedIn has no stories or reels; post the video in the feed.")
        super().validate(target)
        media = self.media_of(target.post)
        if target.post.format == Post.Format.FEED:
            if len(media) > 1:
                raise PermanentError("Use the carousel format for more than one image.")
            if not media and not target.caption and not target.options.get("link"):
                raise PermanentError("A text post needs a caption.")
            if target.options.get("link"):
                # LinkedIn doesn't read the page: we must send the preview's title
                # (and thumbnail) ourselves (Posts API, article content).
                check_link(target.options["link"])
                if not (target.options.get("link_title") or "").strip():
                    raise PermanentError("Give the LinkedIn link a title: LinkedIn doesn't read it from the page.")
                if media and media[0].kind == MediaAsset.Kind.VIDEO:
                    raise PermanentError(
                        "A LinkedIn link post can take an image (shown as the link's preview), not a video.")
            if media and media[0].kind == MediaAsset.Kind.VIDEO:
                v = media[0]
                if v.size_bytes and v.size_bytes > MAX_VIDEO_BYTES:
                    raise PermanentError("LinkedIn videos must be 500 MB or less.")
                if v.duration_seconds and not 3 <= v.duration_seconds <= 30 * 60:
                    raise PermanentError("LinkedIn videos must be 3 seconds to 30 minutes long.")
        else:  # multi-image
            if not 2 <= len(media) <= 20:
                raise PermanentError("LinkedIn multi-image posts take 2 to 20 images.")
            if any(m.kind != MediaAsset.Kind.IMAGE for m in media):
                raise PermanentError("LinkedIn multi-image posts take images only.")

    # -------------------------------------------------------------- publish
    def publish(self, target) -> PublishResult:
        self.validate(target)
        if not isinstance(target.state, dict):
            target.state = {}
        state = target.state
        media = self.media_of(target.post)

        content = None
        link = target.options.get("link") if target.post.format == Post.Format.FEED else None
        if link:
            article = {"source": link, "title": target.options["link_title"].strip()[:400]}
            if (target.options.get("link_description") or "").strip():
                article["description"] = target.options["link_description"].strip()[:4086]
            if media:  # the attached image becomes the preview thumbnail
                article["thumbnail"] = self._upload_images(media[:1], state)[0]
            content = {"article": article}
        elif target.post.format == Post.Format.CAROUSEL:
            urns = self._upload_images(media, state)
            content = {"multiImage": {"images": [
                {"id": u, "altText": getattr(m, "alt_text", "")} for u, m in zip(urns, media)]}}
        elif media and media[0].kind == MediaAsset.Kind.IMAGE:
            content = {"media": {"id": self._upload_images(media, state)[0]}}
            if getattr(media[0], "alt_text", ""):
                content["media"]["altText"] = media[0].alt_text
        elif media:
            content = {"media": {"id": self._upload_video(media[0], state)}}

        body = {
            "author": self.author,
            "commentary": target.caption,
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }
        if content:
            body["content"] = content

        try:
            resp = self.client.post("posts", body)
        except PermanentError as exc:
            if resp_not_ready(exc):
                state["polls"] = state.get("polls", 0) + 1
                if state["polls"] > MAX_POLLS:
                    raise PermanentError("LinkedIn is still processing the media after 20 minutes.")
                return PublishResult(status="processing", state=state, retry_in=30)
            raise
        urn = resp.headers.get("x-restli-id", "")
        return PublishResult(status="published", external_post_id=urn, state=state)

    # -------------------------------------------------------------- uploads
    def _upload_images(self, media, state) -> list[str]:
        urns = state.setdefault("image_urns", [])
        for asset in media[len(urns):]:
            init = self.client.post(
                "images?action=initializeUpload",
                {"initializeUploadRequest": {"owner": self.author}},
            ).json()["value"]
            self.client.put_bytes(init["uploadUrl"], storage.read_bytes(asset.storage_key))
            urns.append(init["image"])
        return urns

    def _upload_video(self, asset: MediaAsset, state) -> str:
        if state.get("video_finalized"):
            return state["video_urn"]
        if not state.get("video_urn"):
            if not asset.size_bytes:
                raise PermanentError("Video size unknown; re-upload the media.")
            init = self.client.post(
                "videos?action=initializeUpload",
                {"initializeUploadRequest": {
                    "owner": self.author,
                    "fileSizeBytes": asset.size_bytes,
                    "uploadCaptions": False,
                    "uploadThumbnail": False,
                }},
            ).json()["value"]
            state["video_urn"] = init["video"]
            state["upload_token"] = init.get("uploadToken", "")
            state["parts"] = init["uploadInstructions"]
            state["etags"] = []

        for part in state["parts"][len(state["etags"]):]:
            chunk = storage.read_bytes(asset.storage_key, part["firstByte"], part["lastByte"])
            resp = self.client.put_bytes(part["uploadUrl"], chunk)
            etag = resp.headers.get("etag") or resp.headers.get("ETag")
            if not etag:
                raise RetryableError("LinkedIn upload returned no ETag.")
            state["etags"].append(etag)

        self.client.post(
            "videos?action=finalizeUpload",
            {"finalizeUploadRequest": {
                "video": state["video_urn"],
                "uploadToken": state["upload_token"],
                "uploadedPartIds": state["etags"],
            }},
        )
        state["video_finalized"] = True
        state["finalized_at"] = timezone.now().isoformat()
        return state["video_urn"]


def resp_not_ready(exc: Exception) -> bool:
    msg = str(exc)
    return any(m in msg for m in NOT_READY_MARKERS)
