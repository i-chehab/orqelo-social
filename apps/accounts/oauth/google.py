"""Google OAuth 2.0 (web server flow) for YouTube.

authorize: https://accounts.google.com/o/oauth2/v2/auth  (access_type=offline,
           prompt=consent so Google returns a refresh token every time)
token:     https://oauth2.googleapis.com/token
Access tokens are short-lived (expires_in, about an hour); we keep the refresh
token and refresh before publishing.
"""

from datetime import timedelta
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.utils import timezone

from apps.accounts.models import SocialAccount

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
TIMEOUT = 30
REFRESH_MARGIN = timedelta(minutes=5)


def authorize_url(state: str, scopes: list[str], redirect_uri: str) -> str:
    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def exchange_code(code: str, redirect_uri: str) -> dict:
    resp = requests.post(TOKEN_URL, data={
        "code": code,
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json()


class RefreshFailed(Exception):
    def __init__(self, message: str, permanent: bool):
        super().__init__(message)
        self.permanent = permanent


def refresh_if_needed(account: SocialAccount) -> None:
    """Refresh the access token if it expires within REFRESH_MARGIN. Saves the account."""
    if account.token_expires_at and account.token_expires_at - REFRESH_MARGIN > timezone.now():
        return
    if not account.refresh_token:
        raise RefreshFailed("No refresh token; reconnect the account.", permanent=True)
    try:
        resp = requests.post(TOKEN_URL, data={
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "refresh_token": account.refresh_token,
            "grant_type": "refresh_token",
        }, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RefreshFailed(f"Network error refreshing token: {exc}", permanent=False) from exc
    if resp.status_code >= 500:
        raise RefreshFailed(f"Google token endpoint {resp.status_code}", permanent=False)
    if resp.status_code >= 400:
        # invalid_grant: revoked, expired, or password changed -> user must reconnect
        raise RefreshFailed(f"Token refresh rejected: {resp.text[:200]}", permanent=True)
    data = resp.json()
    account.access_token = data["access_token"]
    account.token_expires_at = timezone.now() + timedelta(seconds=int(data.get("expires_in", 3600)))
    if data.get("refresh_token"):  # Google may rotate it
        account.refresh_token = data["refresh_token"]
    account.save(update_fields=["access_token", "refresh_token", "token_expires_at", "updated_at"])
