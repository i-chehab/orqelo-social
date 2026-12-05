"""Read comments on our posts and reply to them, per platform.

Only the calls Meta's and Google's references document:
- Facebook Page: GET /{object-id}/comments, reply with POST /{comment-id}/comments
  (Page token; pages_manage_engagement to publish).
- Instagram: GET /{ig-media-id}/comments (instagram_basic + instagram_manage_comments,
  top-level only, max 50 per query), reply with POST /{ig-comment-id}/replies.
- YouTube: commentThreads.list?videoId=, reply with comments.insert
  (snippet.parentId + snippet.textOriginal); scope youtube.force-ssl.
LinkedIn and TikTok aren't supported (no generally available comment API for
this kind of app).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import requests
from django.utils.dateparse import parse_datetime

from apps.accounts.oauth import google
from apps.publishing.adapters.base import AuthError, PermanentError, RetryableError
from apps.publishing.adapters.instagram import InstagramAdapter
from apps.publishing.adapters.meta import MetaGraph

SUPPORTED = ("facebook", "instagram", "youtube")
YT = "https://www.googleapis.com/youtube/v3"
TIMEOUT = 30


@dataclass
class Fetched:
    external_id: str
    author_name: str
    text: str
    commented_at: datetime | None
    from_us: bool
    parent_external_id: str = ""


def _dt(s) -> datetime | None:
    return parse_datetime(s) if isinstance(s, str) else None


# ------------------------------------------------------------------ Facebook
def _fb(account):
    return MetaGraph(account.access_token, label="Facebook")


def fetch_facebook(target) -> list[Fetched]:
    body = _fb(target.account).call("GET", f"{target.external_post_id}/comments",
                                    fields="id,message,created_time,from", limit=50, order="reverse_chronological")
    out = []
    for c in body.get("data", []):
        who = c.get("from") or {}
        out.append(Fetched(c["id"], who.get("name", ""), c.get("message", ""), _dt(c.get("created_time")),
                           from_us=str(who.get("id", "")) == str(target.account.external_id)))
    return out


def reply_facebook(comment, text: str) -> str:
    return _fb(comment.target.account).call("POST", f"{comment.external_id}/comments", message=text)["id"]


# ----------------------------------------------------------------- Instagram
def fetch_instagram(target) -> list[Fetched]:
    ad = InstagramAdapter(target.account)
    body = ad._call("GET", f"{target.external_post_id}/comments", fields="id,text,timestamp,username")
    me = (target.account.display_name or "").lstrip("@").lower()
    return [Fetched(c["id"], c.get("username", ""), c.get("text", ""), _dt(c.get("timestamp")),
                    from_us=bool(me) and (c.get("username") or "").lower() == me)
            for c in body.get("data", [])]


def reply_instagram(comment, text: str) -> str:
    return InstagramAdapter(comment.target.account)._call("POST", f"{comment.external_id}/replies", message=text)["id"]


# ------------------------------------------------------------------- YouTube
def _yt(account, method: str, path: str, **kw) -> dict:
    try:
        google.refresh_if_needed(account)
    except google.RefreshFailed as exc:
        raise (AuthError if exc.permanent else RetryableError)(str(exc)) from exc
    try:
        resp = requests.request(method, f"{YT}/{path}", timeout=TIMEOUT,
                                headers={"Authorization": f"Bearer {account.access_token}"}, **kw)
    except requests.RequestException as exc:
        raise RetryableError(f"Network error: {exc}") from exc
    if resp.status_code == 401:
        raise AuthError("YouTube rejected the token; reconnect the account.")
    if resp.status_code >= 500 or resp.status_code == 429:
        raise RetryableError(f"YouTube {resp.status_code}")
    if resp.status_code >= 400:
        try:
            msg = resp.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            msg = resp.text[:300]
        raise PermanentError(f"YouTube {resp.status_code}: {msg}")
    return resp.json()


def fetch_youtube(target) -> list[Fetched]:
    body = _yt(target.account, "GET", "commentThreads", params={
        "part": "snippet", "videoId": target.external_post_id, "maxResults": 50,
        "textFormat": "plainText", "order": "time"})
    out = []
    for th in body.get("items", []):
        top = th["snippet"]["topLevelComment"]
        s = top["snippet"]
        channel = (s.get("authorChannelId") or {}).get("value", "")
        out.append(Fetched(top["id"], s.get("authorDisplayName", ""), s.get("textOriginal") or s.get("textDisplay", ""),
                           _dt(s.get("publishedAt")), from_us=channel == target.account.external_id))
    return out


def reply_youtube(comment, text: str) -> str:
    body = _yt(comment.target.account, "POST", "comments", params={"part": "snippet"},
               json={"snippet": {"parentId": comment.external_id, "textOriginal": text}})
    return body["id"]


FETCH = {"facebook": fetch_facebook, "instagram": fetch_instagram, "youtube": fetch_youtube}
REPLY = {"facebook": reply_facebook, "instagram": reply_instagram, "youtube": reply_youtube}
