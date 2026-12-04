"""Pieces shared by every OAuth connect provider."""

import secrets
from urllib.parse import urlparse

from django.conf import settings
from django.core import signing

from apps.tenants.models import Tenant

STATE_MAX_AGE = 15 * 60


class ConnectError(Exception):
    """Short machine-readable reason, passed back to Orqelo in the redirect."""


def is_allowed_return_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme in ("https", "http")
        and parsed.hostname in settings.ORQELO_RETURN_URL_HOSTS
        and (parsed.scheme == "https" or parsed.hostname == "localhost")
    )


def make_state(provider: str, tenant: Tenant, user_id: str, return_url: str) -> str:
    return signing.dumps(
        {"tid": tenant.id, "uid": user_id, "ret": return_url, "n": secrets.token_urlsafe(8)},
        salt=f"orqelo-social.oauth.{provider}",
    )


def read_state(provider: str, state: str) -> dict:
    """Raises signing.BadSignature / SignatureExpired on tampered or old state.

    The salt includes the provider, so a state minted for one provider can't
    be replayed against another provider's callback.
    """
    return signing.loads(state, salt=f"orqelo-social.oauth.{provider}", max_age=STATE_MAX_AGE)


def tenant_from_state(state: dict) -> Tenant:
    tenant = Tenant.objects.filter(id=state["tid"], is_active=True).first()
    if not tenant:
        raise ConnectError("tenant_not_found")
    return tenant
