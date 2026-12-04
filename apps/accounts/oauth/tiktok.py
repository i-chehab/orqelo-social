"""TikTok connect flow (Login Kit for web + Content Posting API scopes).

authorize: https://www.tiktok.com/v2/auth/authorize/  (scope is comma-separated;
           redirect_uri must be https and registered exactly)
token:     https://open.tiktokapis.com/v2/oauth/token/
user info: https://open.tiktokapis.com/v2/user/info/

Access tokens last about 2 hours and refresh tokens about 180 days (TikTok
reports both in seconds). Every refresh returns a NEW refresh token, which
must replace the old one.
"""

from datetime import timedelta
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.utils import timezone

from apps.tenants.models import Tenant

from ..models import Platform, SocialAccount
from .common import ConnectError, make_state, tenant_from_state

NAME = "tiktok"
AUTHORIZE_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
USERINFO_URL = "https://open.tiktokapis.com/v2/user/info/"
TIMEOUT = 30
REFRESH_MARGIN = timedelta(minutes=5)


def is_configured() -> bool:
    return bool(settings.TIKTOK_CLIENT_KEY and settings.TIKTOK_CLIENT_SECRET)


def scopes() -> list[str]:
    s = ["user.info.basic", "video.upload"]
    if settings.TIKTOK_DIRECT_POST:
        s.append("video.publish")
    return s


def build_authorize_url(tenant: Tenant, user_id: str, return_url: str) -> str:
    params = {
        "client_key": settings.TIKTOK_CLIENT_KEY,
        "response_type": "code",
        "scope": ",".join(scopes()),
        "redirect_uri": settings.TIKTOK_OAUTH_REDIRECT_URI,
        "state": make_state(NAME, tenant, user_id, return_url),
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def _token_request(**data) -> dict:
    resp = requests.post(
        TOKEN_URL,
        data={"client_key": settings.TIKTOK_CLIENT_KEY,
              "client_secret": settings.TIKTOK_CLIENT_SECRET, **data},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=TIMEOUT,
    )
    body = resp.json() if resp.content else {}
    if resp.status_code >= 400 or "access_token" not in body:
        raise requests.HTTPError(f"TikTok token {resp.status_code}: {resp.text[:200]}",
                                 response=resp)
    return body


def _apply_token(account_fields: dict, token: dict) -> dict:
    now = timezone.now()
    account_fields.update({
        "access_token": token["access_token"],
        "token_expires_at": now + timedelta(seconds=int(token.get("expires_in", 7200))),
        "scopes": (token.get("scope") or "").replace(",", " ").split(),
    })
    if token.get("refresh_token"):
        account_fields["refresh_token"] = token["refresh_token"]
    return account_fields


def complete_connect(state: dict, code: str) -> int:
    tenant = tenant_from_state(state)
    try:
        token = _token_request(
            code=code, grant_type="authorization_code",
            redirect_uri=settings.TIKTOK_OAUTH_REDIRECT_URI,
        )
        me = requests.get(
            USERINFO_URL, params={"fields": "open_id,display_name"},
            headers={"Authorization": f"Bearer {token['access_token']}"}, timeout=TIMEOUT,
        )
        me.raise_for_status()
        user = (me.json().get("data") or {}).get("user") or {}
        open_id = token.get("open_id") or user["open_id"]
    except (requests.RequestException, KeyError, ValueError) as exc:
        raise ConnectError("token_exchange_failed") from exc

    defaults = _apply_token({
        "display_name": user.get("display_name", ""),
        "extra": {"connected_by": state["uid"]},
        "status": SocialAccount.Status.ACTIVE,
    }, token)
    SocialAccount.objects.update_or_create(
        tenant=tenant, platform=Platform.TIKTOK, external_id=open_id, defaults=defaults,
    )
    return 1


class RefreshFailed(Exception):
    def __init__(self, message: str, permanent: bool):
        super().__init__(message)
        self.permanent = permanent


def refresh_if_needed(account: SocialAccount) -> None:
    if account.token_expires_at and account.token_expires_at - REFRESH_MARGIN > timezone.now():
        return
    if not account.refresh_token:
        raise RefreshFailed("No refresh token; reconnect the account.", permanent=True)
    try:
        token = _token_request(grant_type="refresh_token", refresh_token=account.refresh_token)
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else 0
        raise RefreshFailed(str(exc), permanent=status < 500) from exc
    except (requests.RequestException, ValueError) as exc:
        raise RefreshFailed(f"Network error refreshing token: {exc}", permanent=False) from exc
    fields = _apply_token({}, token)
    for k, v in fields.items():
        setattr(account, k, v)
    account.save(update_fields=[*fields.keys(), "updated_at"])
