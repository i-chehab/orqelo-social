"""X (Twitter) connect flow: OAuth 2.0 authorization code with PKCE.

authorize: https://x.com/i/oauth2/authorize   (code_challenge, S256)
token:     https://api.x.com/2/oauth2/token   (confidential client: HTTP Basic
           with client id + secret; form-encoded body)
me:        https://api.x.com/2/users/me

Access tokens last about 2 hours. offline.access gives a refresh token; when a
refresh returns a new refresh token it replaces the old one.

The PKCE verifier must stay on the server, so it goes in the cache keyed by a
hash of the signed state, never in the state itself (the state travels
through the browser and X).
"""

import base64
import hashlib
import secrets
from datetime import timedelta
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from apps.tenants.models import Tenant

from ..models import Platform, SocialAccount
from .common import STATE_MAX_AGE, ConnectError, make_state, save_account, tenant_from_state

NAME = "x"
AUTHORIZE_URL = "https://x.com/i/oauth2/authorize"
TOKEN_URL = "https://api.x.com/2/oauth2/token"
REVOKE_URL = "https://api.x.com/2/oauth2/revoke"
ME_URL = "https://api.x.com/2/users/me"
SCOPES = ["tweet.read", "tweet.write", "users.read", "media.write", "offline.access"]
TIMEOUT = 30
REFRESH_MARGIN = timedelta(minutes=5)


def is_configured() -> bool:
    return bool(settings.X_CLIENT_ID and settings.X_CLIENT_SECRET)


def _verifier_key(state: str) -> str:
    return "x_pkce:" + hashlib.sha256(state.encode()).hexdigest()


def build_authorize_url(tenant: Tenant, user_id: str, return_url: str) -> str:
    state = make_state(NAME, tenant, user_id, return_url)
    verifier = secrets.token_urlsafe(64)[:96]
    cache.set(_verifier_key(state), verifier, STATE_MAX_AGE)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params = {
        "response_type": "code",
        "client_id": settings.X_CLIENT_ID,
        "redirect_uri": settings.X_OAUTH_REDIRECT_URI,
        "scope": " ".join(SCOPES),
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def basic_auth() -> tuple[str, str]:
    return (settings.X_CLIENT_ID, settings.X_CLIENT_SECRET)


def _token_request(**data) -> dict:
    resp = requests.post(TOKEN_URL, data=data, auth=basic_auth(), timeout=TIMEOUT,
                         headers={"Content-Type": "application/x-www-form-urlencoded"})
    body = resp.json() if resp.content else {}
    if resp.status_code >= 400 or "access_token" not in body:
        raise requests.HTTPError(f"X token {resp.status_code}: {resp.text[:200]}", response=resp)
    return body


def _apply_token(fields: dict, token: dict) -> dict:
    fields.update({
        "access_token": token["access_token"],
        "token_expires_at": timezone.now() + timedelta(seconds=int(token.get("expires_in", 7200))),
        "scopes": (token.get("scope") or "").split(),
    })
    if token.get("refresh_token"):
        fields["refresh_token"] = token["refresh_token"]
    return fields


def complete_connect(state: dict, code: str) -> int:
    tenant = tenant_from_state(state)
    raw_state = state.get("_raw", "")  # set by the callback view
    verifier = cache.get(_verifier_key(raw_state)) if raw_state else None
    if not verifier:
        raise ConnectError("pkce_expired")
    cache.delete(_verifier_key(raw_state))
    try:
        token = _token_request(code=code, grant_type="authorization_code",
                               redirect_uri=settings.X_OAUTH_REDIRECT_URI, code_verifier=verifier)
        me = requests.get(ME_URL, headers={"Authorization": f"Bearer {token['access_token']}"},
                          params={"user.fields": "profile_image_url,verified_type"}, timeout=TIMEOUT)
        me.raise_for_status()
        user = me.json()["data"]
        user_id = str(user["id"])
    except (requests.RequestException, KeyError, ValueError) as exc:
        raise ConnectError("token_exchange_failed") from exc

    defaults = _apply_token({
        "display_name": f"@{user.get('username')}" if user.get("username") else user.get("name", ""),
        "extra": {"connected_by": state["uid"], "name": user.get("name", ""),
                  "username": user.get("username", ""), "verified_type": user.get("verified_type", ""),
                  "avatar_url": user.get("profile_image_url", "")},
        "status": SocialAccount.Status.ACTIVE,
    }, token)
    return int(save_account(state, tenant, Platform.X, user_id, defaults))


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
        token = _token_request(grant_type="refresh_token", refresh_token=account.refresh_token,
                               client_id=settings.X_CLIENT_ID)
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else 0
        raise RefreshFailed(str(exc), permanent=400 <= status < 500 and status != 429) from exc
    except (requests.RequestException, ValueError) as exc:
        raise RefreshFailed(f"Network error refreshing token: {exc}", permanent=False) from exc
    fields = _apply_token({}, token)
    for k, v in fields.items():
        setattr(account, k, v)
    account.save(update_fields=[*fields.keys(), "updated_at"])
