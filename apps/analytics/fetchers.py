"""Read a published post's numbers from each platform.

Each fetcher returns a dict with any of: views, reach, likes, comments,
shares, saved — or None when the platform/format isn't supported.

- YouTube: videos.list?part=statistics (works with the youtube.readonly scope
  we already request).
- Instagram (ANALYTICS_META): GET /{media}/insights. Needs the
  instagram_manage_insights permission (App Review). Carousels ("albums") have
  no insights, and story insights only exist for 24 h, so both are skipped.
- Facebook (ANALYTICS_META): reactions / comments / shares counts on the Page
  post via pages_read_engagement. Only photo/text/multi-photo posts; video
  and reel IDs are video objects, not posts, so they're skipped for now.
- LinkedIn and TikTok: not yet (each needs another permission).
"""

import requests
from django.conf import settings

from apps.accounts.models import Platform
from apps.accounts.oauth import google
from apps.posts.models import Post, PostTarget
from apps.publishing.adapters import AuthError, RetryableError
from apps.publishing.adapters.meta import MetaGraph

TIMEOUT = 30
IG_FEED_METRICS = ["views", "reach", "likes", "comments", "shares", "saved"]
IG_NAME_MAP = {"views": "views", "reach": "reach", "likes": "likes", "comments": "comments",
               "shares": "shares", "saved": "saved"}


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def youtube(target: PostTarget) -> dict | None:
    account = target.account
    try:
        google.refresh_if_needed(account)
    except google.RefreshFailed as exc:
        raise (AuthError if exc.permanent else RetryableError)(str(exc)) from exc
    try:
        resp = requests.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params={"part": "statistics", "id": target.external_post_id},
            headers={"Authorization": f"Bearer {account.access_token}"}, timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        raise RetryableError(str(exc)) from exc
    if resp.status_code == 401:
        raise AuthError("YouTube token rejected")
    if resp.status_code >= 400:
        raise RetryableError(f"YouTube {resp.status_code}")
    items = resp.json().get("items") or []
    if not items:
        return None  # deleted or private
    st = items[0].get("statistics") or {}
    out = {"views": _int(st.get("viewCount")), "likes": _int(st.get("likeCount")),
           "comments": _int(st.get("commentCount"))}
    return {k: v for k, v in out.items() if v is not None}


def instagram(target: PostTarget) -> dict | None:
    if target.post.format in (Post.Format.CAROUSEL, Post.Format.STORY):
        return None
    host = "graph.instagram.com" if target.account.extra.get("login_type") == "instagram" else "graph.facebook.com"
    graph = MetaGraph(target.account.access_token, host, "Instagram")
    data = graph.call("GET", f"{target.external_post_id}/insights",
                      metric=",".join(IG_FEED_METRICS)).get("data", [])
    out = {}
    for row in data:
        name = IG_NAME_MAP.get(row.get("name"))
        if not name:
            continue
        value = (row.get("total_value") or {}).get("value")
        if value is None and row.get("values"):
            value = row["values"][0].get("value")
        if _int(value) is not None:
            out[name] = _int(value)
    return out


def facebook(target: PostTarget) -> dict | None:
    if target.post.format not in (Post.Format.FEED, Post.Format.CAROUSEL):
        return None
    if target.post.media.filter(kind="video").exists():
        return None
    graph = MetaGraph(target.account.access_token, label="Facebook")
    res = graph.call(
        "GET", target.external_post_id,
        fields="reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0),shares",
    )
    out = {
        "likes": _int(((res.get("reactions") or {}).get("summary") or {}).get("total_count")),
        "comments": _int(((res.get("comments") or {}).get("summary") or {}).get("total_count")),
        "shares": _int((res.get("shares") or {}).get("count")) or 0,
    }
    return {k: v for k, v in out.items() if v is not None}


def get_fetcher(platform: str):
    if platform == Platform.YOUTUBE:
        return youtube
    if settings.ANALYTICS_META and platform == Platform.INSTAGRAM:
        return instagram
    if settings.ANALYTICS_META and platform == Platform.FACEBOOK:
        return facebook
    return None
