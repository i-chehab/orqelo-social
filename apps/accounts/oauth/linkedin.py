"""LinkedIn connect flow (OpenID Connect + Share on LinkedIn).

authorize: https://www.linkedin.com/oauth/v2/authorization
token:     https://www.linkedin.com/oauth/v2/accessToken
userinfo:  https://api.linkedin.com/v2/userinfo  (sub = member ID)

Tokens last 60 days. LinkedIn issues refresh tokens only to approved
partners, so we store expires_at and the user reconnects when it lapses.
If a refresh_token does come back, we keep it for a later refresh job.
"""

from datetime import timedelta
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.utils import timezone

from apps.tenants.models import Tenant

from ..models import Platform, SocialAccount
from .common import ConnectError, make_state, tenant_from_state

NAME = "linkedin"
AUTHORIZE_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
USERINFO_URL = "https://api.linkedin.com/v2/userinfo"
TIMEOUT = 30


def is_configured() -> bool:
    return bool(settings.LINKEDIN_CLIENT_ID and settings.LINKEDIN_CLIENT_SECRET)


def build_authorize_url(tenant: Tenant, user_id: str, return_url: str) -> str:
    params = {
        "response_type": "code",
        "client_id": settings.LINKEDIN_CLIENT_ID,
        "redirect_uri": settings.LINKEDIN_OAUTH_REDIRECT_URI,
        "state": make_state(NAME, tenant, user_id, return_url),
        "scope": " ".join(settings.LINKEDIN_OAUTH_SCOPES),
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def complete_connect(state: dict, code: str) -> int:
    tenant = tenant_from_state(state)
    try:
        resp = requests.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": settings.LINKEDIN_CLIENT_ID,
                "client_secret": settings.LINKEDIN_CLIENT_SECRET,
                "redirect_uri": settings.LINKEDIN_OAUTH_REDIRECT_URI,
            },
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        token = resp.json()
        access = token["access_token"]

        me = requests.get(
            USERINFO_URL, headers={"Authorization": f"Bearer {access}"}, timeout=TIMEOUT
        )
        me.raise_for_status()
        profile = me.json()
        sub = profile["sub"]
    except (requests.RequestException, KeyError, ValueError) as exc:
        raise ConnectError("token_exchange_failed") from exc

    expires_in = token.get("expires_in")
    SocialAccount.objects.update_or_create(
        tenant=tenant, platform=Platform.LINKEDIN, external_id=f"urn:li:person:{sub}",
        defaults={
            "display_name": profile.get("name", ""),
            "access_token": access,
            "refresh_token": token.get("refresh_token", ""),
            "token_expires_at": (
                timezone.now() + timedelta(seconds=int(expires_in)) if expires_in else None
            ),
            "scopes": (token.get("scope") or "").replace(",", " ").split(),
            "extra": {"connected_by": state["uid"], "kind": "person"},
            "status": SocialAccount.Status.ACTIVE,
        },
    )
    return 1
