"""YouTube connect flow (Google OAuth, then list the user's channel)."""

from datetime import timedelta

import requests
from django.conf import settings
from django.utils import timezone

from apps.tenants.models import Tenant

from ..models import Platform, SocialAccount
from . import google
from .common import ConnectError, make_state, tenant_from_state

NAME = "youtube"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"


def is_configured() -> bool:
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def build_authorize_url(tenant: Tenant, user_id: str, return_url: str) -> str:
    return google.authorize_url(
        make_state(NAME, tenant, user_id, return_url),
        settings.YOUTUBE_OAUTH_SCOPES,
        settings.YOUTUBE_OAUTH_REDIRECT_URI,
    )


def complete_connect(state: dict, code: str) -> int:
    tenant = tenant_from_state(state)
    try:
        token = google.exchange_code(code, settings.YOUTUBE_OAUTH_REDIRECT_URI)
        access = token["access_token"]
        resp = requests.get(
            CHANNELS_URL, params={"part": "snippet", "mine": "true"},
            headers={"Authorization": f"Bearer {access}"}, timeout=google.TIMEOUT,
        )
        resp.raise_for_status()
        channels = resp.json().get("items", [])
    except (requests.RequestException, KeyError, ValueError) as exc:
        raise ConnectError("token_exchange_failed") from exc

    if not channels:
        raise ConnectError("no_channel")
    expires_at = timezone.now() + timedelta(seconds=int(token.get("expires_in", 3600)))
    for ch in channels:
        defaults = {
            "display_name": (ch.get("snippet") or {}).get("title", ""),
            "access_token": access,
            "token_expires_at": expires_at,
            "scopes": (token.get("scope") or "").split(),
            "extra": {"connected_by": state["uid"]},
            "status": SocialAccount.Status.ACTIVE,
        }
        if token.get("refresh_token"):  # don't wipe a stored one if Google omits it
            defaults["refresh_token"] = token["refresh_token"]
        SocialAccount.objects.update_or_create(
            tenant=tenant, platform=Platform.YOUTUBE, external_id=ch["id"], defaults=defaults,
        )
    return len(channels)
