"""Meta (Facebook Login) connect flow for Facebook Pages and linked Instagram accounts.

1. Orqelo calls POST /api/v1/connect/meta/ with {return_url}; we return the
   Facebook dialog URL with a signed `state`.
2. Meta redirects the browser to /oauth/meta/callback?code&state.
3. We exchange the code for a user token, upgrade it to a long-lived token
   (~60 days), list the user's Pages with /me/accounts, and store each Page
   token. Page tokens obtained from a long-lived user token have no expiry date.
   Each Page's linked Instagram business account is stored too, using the
   Page token.
4. The browser is sent back to return_url with ?meta=connected&count=N
   or ?meta=error&reason=...
"""

import logging
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.publishing.adapters.meta import MetaGraph
from apps.tenants.models import Tenant

from ..models import Platform, SocialAccount
from .common import ConnectError, make_state, save_account, tenant_from_state

log = logging.getLogger(__name__)

NAME = "meta"
MAX_PAGE_LISTS = 10  # pagination guard for /me/accounts


def is_configured() -> bool:
    return bool(settings.META_APP_ID and settings.META_APP_SECRET)


# ------------------------------------------------------------------ start
def build_authorize_url(tenant: Tenant, user_id: str, return_url: str) -> str:
    state = make_state(NAME, tenant, user_id, return_url)
    params = {
        "client_id": settings.META_APP_ID,
        "redirect_uri": settings.META_OAUTH_REDIRECT_URI,
        "state": state,
        "response_type": "code",
    }
    if settings.META_LOGIN_CONFIG_ID:
        params["config_id"] = settings.META_LOGIN_CONFIG_ID
    else:
        params["scope"] = ",".join(settings.META_OAUTH_SCOPES)
    return f"https://www.facebook.com/{settings.META_GRAPH_VERSION}/dialog/oauth?{urlencode(params)}"


# --------------------------------------------------------------- callback
def complete_connect(state: dict, code: str) -> int:
    """Exchange the code, store Page + Instagram accounts. Returns accounts saved."""
    tenant = tenant_from_state(state)

    app = MetaGraph(None, label="Meta OAuth")
    try:
        short = app.call(
            "GET", "oauth/access_token",
            client_id=settings.META_APP_ID,
            client_secret=settings.META_APP_SECRET,
            redirect_uri=settings.META_OAUTH_REDIRECT_URI,
            code=code,
        )["access_token"]
        exchanged = app.call(
            "GET", "oauth/access_token",
            grant_type="fb_exchange_token",
            client_id=settings.META_APP_ID,
            client_secret=settings.META_APP_SECRET,
            fb_exchange_token=short,
        )
        long_lived = exchanged["access_token"]
        pages = _list_pages(long_lived)
    except Exception as exc:  # PublishError subclasses, KeyError on odd responses
        raise ConnectError("token_exchange_failed") from exc

    if not pages:
        raise ConnectError("no_pages")
    user_token = {"token": long_lived, "expires_in": exchanged.get("expires_in"),
                  "fb_user_id": _fb_user_id(long_lived)}
    return _save_accounts(state, tenant, pages, user_token)


def _fb_user_id(user_token: str) -> str:
    """App-scoped ID of the person who connected. Meta's data-deletion callback
    and permission revoke both name the user by it. Best effort."""
    try:
        return str(MetaGraph(user_token, label="Meta OAuth").call("GET", "me", fields="id")["id"])
    except Exception:
        log.warning("Could not read the Meta user ID; data-deletion requests won't match these accounts")
        return ""


def _list_pages(user_token: str) -> list[dict]:
    graph = MetaGraph(user_token, label="Meta OAuth")
    pages, path = [], "me/accounts"
    params = {"fields": "id,name,access_token,instagram_business_account{id,username}", "limit": 100}
    for _ in range(MAX_PAGE_LISTS):
        res = graph.call("GET", path, **params)
        pages.extend(res.get("data", []))
        nxt = (res.get("paging") or {}).get("next")
        if not nxt:
            break
        path, params = nxt, {}  # the next URL already carries the query
    return pages


@transaction.atomic
def _save_accounts(state: dict, tenant: Tenant, pages: list[dict], user_token: dict) -> int:
    user_id = state["uid"]
    saved = 0
    fb_extra = {"connected_by": user_id}
    if user_token.get("fb_user_id"):
        fb_extra["fb_user_id"] = user_token["fb_user_id"]
    if user_token.get("expires_in"):
        fb_extra["secondary_expires_at"] = (
            timezone.now() + timedelta(seconds=int(user_token["expires_in"]))
        ).isoformat()
    for page in pages:
        token = page.get("access_token")
        if not token:
            continue  # user lacks a task on this Page that yields a token
        saved += save_account(
            state, tenant, Platform.FACEBOOK, page["id"], {
                "display_name": page.get("name", ""),
                "access_token": token,
                "secondary_token": user_token["token"],
                "token_expires_at": None,
                "extra": fb_extra,
                "status": SocialAccount.Status.ACTIVE,
            },
        )
        ig = page.get("instagram_business_account")
        if ig and ig.get("id"):
            saved += save_account(
                state, tenant, Platform.INSTAGRAM, ig["id"], {
                    "display_name": ig.get("username", ""),
                    "access_token": token,
                    "token_expires_at": None,
                    "extra": {"connected_by": user_id, "page_id": page["id"],
                              "login_type": "facebook",
                              **({"fb_user_id": user_token["fb_user_id"]}
                                 if user_token.get("fb_user_id") else {})},
                    "status": SocialAccount.Status.ACTIVE,
                },
            )
    return saved
