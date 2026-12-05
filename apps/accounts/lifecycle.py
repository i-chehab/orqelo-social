"""Ending access: revoke a connection at the platform, and delete accounts.

Revoking is best effort and never blocks a disconnect: the tokens are deleted
here either way. Endpoints (checked against each platform's docs, 2026-12):
  YouTube  POST https://oauth2.googleapis.com/revoke  (form: token)
  TikTok   POST https://open.tiktokapis.com/v2/oauth/revoke/
           (form: client_key, client_secret, token)
  Meta     DELETE /{app-scoped user id}/permissions with the user token;
           removes the app for that person, so all their Pages lose access
  X        POST https://api.x.com/2/oauth2/revoke (Basic client auth; form: token,
           token_type_hint, client_id)
  LinkedIn no revoke call: we only delete the tokens (no documented
           endpoint confirmed for our app type)

A revoke can cut off other accounts that share the same grant, so it is
skipped while any other connected account (in any tenant) uses that identity:
  Meta: same fb_user_id. TikTok, YouTube and X: same platform account ID.
Note for YouTube: Google revokes the whole grant of the Google identity; two
different channels on one identity are not detected here.
"""

import logging

import requests
from django.conf import settings
from django.db import transaction

from .models import Platform, SocialAccount

log = logging.getLogger(__name__)
TIMEOUT = 10

GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
TIKTOK_REVOKE_URL = "https://open.tiktokapis.com/v2/oauth/revoke/"
X_REVOKE_URL = "https://api.x.com/2/oauth2/revoke"


def _others_share_identity(account: SocialAccount) -> bool:
    others = SocialAccount.objects.exclude(id=account.id)
    if account.platform in (Platform.FACEBOOK, Platform.INSTAGRAM):
        fb_user = (account.extra or {}).get("fb_user_id")
        return not fb_user or others.filter(extra__fb_user_id=fb_user).exists()
    return others.filter(platform=account.platform, external_id=account.external_id).exists()


def revoke_remote(account: SocialAccount) -> str:
    """Revoke our access at the platform. Returns a short outcome for logs/tests:
    revoked / shared / unsupported / failed / not_configured."""
    if account.platform == Platform.LINKEDIN:
        return "unsupported"
    if _others_share_identity(account):
        return "shared"
    try:
        if account.platform == Platform.YOUTUBE:
            token = account.refresh_token or account.access_token
            resp = requests.post(GOOGLE_REVOKE_URL, data={"token": token}, timeout=TIMEOUT)
        elif account.platform == Platform.TIKTOK:
            if not (settings.TIKTOK_CLIENT_KEY and settings.TIKTOK_CLIENT_SECRET):
                return "not_configured"
            resp = requests.post(TIKTOK_REVOKE_URL, data={
                "client_key": settings.TIKTOK_CLIENT_KEY,
                "client_secret": settings.TIKTOK_CLIENT_SECRET,
                "token": account.access_token,
            }, timeout=TIMEOUT)
        elif account.platform == Platform.X:
            if not (settings.X_CLIENT_ID and settings.X_CLIENT_SECRET):
                return "not_configured"
            resp = requests.post(X_REVOKE_URL, auth=(settings.X_CLIENT_ID, settings.X_CLIENT_SECRET), data={
                "token": account.refresh_token or account.access_token,
                "token_type_hint": "refresh_token" if account.refresh_token else "access_token",
                "client_id": settings.X_CLIENT_ID,
            }, timeout=TIMEOUT)
        else:  # Facebook Page or Instagram via Facebook Login
            from apps.publishing.adapters.meta import graph_url

            # The user token: kept as secondary_token on Facebook Page rows.
            user_token = account.secondary_token or SocialAccount.objects.filter(
                platform=Platform.FACEBOOK, extra__fb_user_id=account.extra["fb_user_id"],
            ).exclude(secondary_token="").values_list("secondary_token", flat=True).first()
            if not user_token:
                return "failed"
            resp = requests.delete(f"{graph_url()}/{account.extra['fb_user_id']}/permissions",
                                   params={"access_token": user_token}, timeout=TIMEOUT)
    except requests.RequestException as exc:
        log.warning("Revoke for account %s failed: %s", account.id, exc)
        return "failed"
    if resp.status_code >= 400:
        # An already-revoked or expired token also lands here; nothing more to do.
        log.info("Revoke for account %s returned HTTP %s", account.id, resp.status_code)
        return "failed"
    return "revoked"


def disconnect(account: SocialAccount) -> str:
    """Revoke (best effort), then delete the account and its post targets."""
    outcome = revoke_remote(account)
    log.info("Disconnected %s account %s (revoke: %s)", account.platform, account.id, outcome)
    account.delete()
    return outcome


def disconnect_all(accounts) -> dict:
    """Disconnect many accounts. Meta accounts sharing one person are revoked once:
    revoke_remote skips while another row shares the identity, so delete the
    others first and revoke with the last one."""
    outcomes: dict[str, int] = {}
    # Facebook Page rows hold the Meta user token, so they go last.
    ordered = sorted(accounts, key=lambda a: a.platform == Platform.FACEBOOK)
    for account in ordered:
        with transaction.atomic():
            outcome = disconnect(account)
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    return outcomes
