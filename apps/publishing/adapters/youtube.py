"""YouTube uploads via videos.insert with the resumable upload protocol.

Per Google's docs:
- Start: POST upload/youtube/v3/videos?uploadType=resumable&part=snippet,status
  with X-Upload-Content-Length / X-Upload-Content-Type -> Location = session URI.
- Upload in chunks: PUT with Content-Range; every chunk but the last is the same
  size and a multiple of 256 KB. Intermediate chunks return 308, the last 200/201.
- After an interruption: PUT with "Content-Range: bytes */TOTAL" to learn what
  the server has (308 + Range header), then resume from the next byte.
- 500/502/503/504 or a dropped connection -> retry; 404 -> session expired,
  start over.

Shorts are regular uploads; YouTube decides from the video itself (vertical,
short). Format "reel" and "feed" both upload a video.
"""

import json
import logging

import requests

from apps.accounts.oauth import google
from apps.posts import storage
from apps.posts.models import MediaAsset, Post

from .base import AuthError, BaseAdapter, PermanentError, PublishResult, RetryableError

log = logging.getLogger(__name__)

UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
CHUNK = 8 * 1024 * 1024  # 32 x 256 KB
TIMEOUT = 120
RETRYABLE_STATUS = {500, 502, 503, 504}
QUOTA_REASONS = {"quotaExceeded", "rateLimitExceeded", "userRateLimitExceeded",
                 "uploadLimitExceeded"}
TITLE_MAX = 100


def google_error(resp: requests.Response, label="YouTube"):
    try:
        err = resp.json().get("error", {})
    except ValueError:
        err = {}
    reasons = {e.get("reason") for e in err.get("errors", []) if isinstance(e, dict)}
    msg = f"{label} {resp.status_code}: {err.get('message') or resp.text[:300]}"
    if resp.status_code == 401:
        return AuthError(msg)
    if resp.status_code in RETRYABLE_STATUS or resp.status_code == 429 or reasons & QUOTA_REASONS:
        return RetryableError(msg)
    return PermanentError(msg)


class YouTubeAdapter(BaseAdapter):
    platform = "youtube"
    supported_formats = {Post.Format.FEED, Post.Format.REEL}

    def validate(self, target):
        super().validate(target)
        media = self.media_of(target.post)
        if len(media) != 1 or media[0].kind != MediaAsset.Kind.VIDEO:
            raise PermanentError("YouTube needs exactly one video.")
        if not media[0].size_bytes:
            raise PermanentError("Video size unknown; re-upload the media.")
        privacy = target.options.get("privacy", "public")
        if privacy not in ("public", "unlisted", "private"):
            raise PermanentError("privacy must be public, unlisted or private.")

    # -------------------------------------------------------------- publish
    def publish(self, target) -> PublishResult:
        self.validate(target)
        try:
            google.refresh_if_needed(self.account)
        except google.RefreshFailed as exc:
            raise (AuthError if exc.permanent else RetryableError)(str(exc)) from exc

        if not isinstance(target.state, dict):
            target.state = {}
        state = target.state
        asset = self.media_of(target.post)[0]
        total = asset.size_bytes

        if not state.get("session_uri"):
            state["session_uri"] = self._start_session(target, asset)
            state["offset"] = 0
        else:
            # Resuming after a failure: ask the server what it has.
            done = self._query(state, total)
            if done:
                return done

        while state["offset"] < total:
            first = state["offset"]
            last = min(first + CHUNK, total) - 1
            data = storage.read_bytes(asset.storage_key, first, last)
            try:
                resp = requests.put(
                    state["session_uri"], data=data,
                    headers={**self._auth(), "Content-Length": str(len(data)),
                             "Content-Range": f"bytes {first}-{last}/{total}"},
                    timeout=TIMEOUT,
                )
            except requests.RequestException as exc:
                raise RetryableError(f"Upload interrupted: {exc}") from exc
            done = self._handle_upload_response(resp, state)
            if done:
                return done
        # Every byte sent but no 200/201 yet; check once more.
        done = self._query(state, total)
        if done:
            return done
        raise RetryableError("Upload finished but YouTube hasn't confirmed it yet.")

    # -------------------------------------------------------------- helpers
    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {self.account.access_token}"}

    def _metadata(self, target) -> dict:
        opts = target.options
        caption = target.caption or ""
        title = (opts.get("title") or caption.split("\n", 1)[0] or "Untitled").strip()
        return {
            "snippet": {
                "title": title[:TITLE_MAX],
                "description": caption,
                "categoryId": str(opts.get("category_id", "22")),
                **({"tags": opts["tags"]} if opts.get("tags") else {}),
            },
            "status": {
                "privacyStatus": opts.get("privacy", "public"),
                "selfDeclaredMadeForKids": bool(opts.get("made_for_kids", False)),
                # YouTube's altered or synthetic content disclosure
                "containsSyntheticMedia": bool(opts.get("ai_generated", False)),
            },
        }

    def _start_session(self, target, asset: MediaAsset) -> str:
        try:
            resp = requests.post(
                UPLOAD_URL,
                params={"uploadType": "resumable", "part": "snippet,status"},
                data=json.dumps(self._metadata(target)),
                headers={
                    **self._auth(),
                    "Content-Type": "application/json; charset=UTF-8",
                    "X-Upload-Content-Length": str(asset.size_bytes),
                    "X-Upload-Content-Type": asset.mime_type or "video/*",
                },
                timeout=TIMEOUT,
            )
        except requests.RequestException as exc:
            raise RetryableError(f"Network error: {exc}") from exc
        if resp.status_code >= 400:
            raise google_error(resp)
        uri = resp.headers.get("Location")
        if not uri:
            raise RetryableError("YouTube didn't return an upload session URI.")
        return uri

    def _query(self, state, total) -> PublishResult | None:
        try:
            resp = requests.put(
                state["session_uri"],
                headers={**self._auth(), "Content-Length": "0",
                         "Content-Range": f"bytes */{total}"},
                timeout=TIMEOUT,
            )
        except requests.RequestException as exc:
            raise RetryableError(f"Network error: {exc}") from exc
        return self._handle_upload_response(resp, state)

    def _handle_upload_response(self, resp, state) -> PublishResult | None:
        if resp.status_code in (200, 201):
            video = resp.json()
            vid = video["id"]
            return PublishResult(
                status="published", external_post_id=vid,
                external_url=f"https://www.youtube.com/watch?v={vid}", state=state,
            )
        if resp.status_code == 308:
            rng = resp.headers.get("Range")  # "bytes=0-999999"; absent = nothing stored
            state["offset"] = int(rng.split("-")[1]) + 1 if rng else 0
            return None
        if resp.status_code == 404:
            for k in ("session_uri", "offset"):
                state.pop(k, None)
            raise RetryableError("Upload session expired; starting over.")
        raise google_error(resp)
