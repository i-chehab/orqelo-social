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

import secrets
from urllib.parse import urlencode, urlparse

from django.conf import settings
from django.core import signing
from django.db import transaction

from apps.publishing.adapters.meta import MetaGraph
from apps.tenants.models import Tenant

from .models import Platform, SocialAccount

STATE_SALT = "orqelo-social.meta-oauth"
STATE_MAX_AGE = 15 * 60
MAX_PAGE_LISTS = 10  # pagination guard for /me/accounts


class ConnectError(Exception):
    """Short machine-readable reason, passed back to Orqelo in the redirect."""


# ------------------------------------------------------------------ start
def is_allowed_return_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme in ("https", "http")
        and parsed.hostname in settings.ORQELO_RETURN_URL_HOSTS
        and (parsed.scheme == "https" or parsed.hostname == "localhost")
    )


def build_authorize_url(tenant: Tenant, user_id: str, return_url: str) -> str:
    state = signing.dumps(
        {"tid": tenant.id, "uid": user_id, "ret": return_url, "n": secrets.token_urlsafe(8)},
        salt=STATE_SALT,
    )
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


def read_state(state: str) -> dict:
    """Raises signing.BadSignature / SignatureExpired on tampered or old state."""
    return signing.loads(state, salt=STATE_SALT, max_age=STATE_MAX_AGE)


# --------------------------------------------------------------- callback
def complete_connect(state: dict, code: str) -> int:
    """Exchange the code, store Page + Instagram accounts. Returns accounts saved."""
    tenant = Tenant.objects.filter(id=state["tid"], is_active=True).first()
    if not tenant:
        raise ConnectError("tenant_not_found")

    app = MetaGraph(None, label="Meta OAuth")
    try:
        short = app.call(
            "GET", "oauth/access_token",
            client_id=settings.META_APP_ID,
            client_secret=settings.META_APP_SECRET,
            redirect_uri=settings.META_OAUTH_REDIRECT_URI,
            code=code,
        )["access_token"]
        long_lived = app.call(
            "GET", "oauth/access_token",
            grant_type="fb_exchange_token",
            client_id=settings.META_APP_ID,
            client_secret=settings.META_APP_SECRET,
            fb_exchange_token=short,
        )["access_token"]
        pages = _list_pages(long_lived)
    except Exception as exc:  # PublishError subclasses, KeyError on odd responses
        raise ConnectError("token_exchange_failed") from exc

    if not pages:
        raise ConnectError("no_pages")
    return _save_accounts(tenant, state["uid"], pages)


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
def _save_accounts(tenant: Tenant, user_id: str, pages: list[dict]) -> int:
    saved = 0
    for page in pages:
        token = page.get("access_token")
        if not token:
            continue  # user lacks a task on this Page that yields a token
        SocialAccount.objects.update_or_create(
            tenant=tenant, platform=Platform.FACEBOOK, external_id=page["id"],
            defaults={
                "display_name": page.get("name", ""),
                "access_token": token,
                "token_expires_at": None,
                "extra": {"connected_by": user_id},
                "status": SocialAccount.Status.ACTIVE,
            },
        )
        saved += 1
        ig = page.get("instagram_business_account")
        if ig and ig.get("id"):
            SocialAccount.objects.update_or_create(
                tenant=tenant, platform=Platform.INSTAGRAM, external_id=ig["id"],
                defaults={
                    "display_name": ig.get("username", ""),
                    "access_token": token,
                    "token_expires_at": None,
                    "extra": {"connected_by": user_id, "page_id": page["id"],
                              "login_type": "facebook"},
                    "status": SocialAccount.Status.ACTIVE,
                },
            )
            saved += 1
    return saved
