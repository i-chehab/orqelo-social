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


def save_account(state: dict, tenant: Tenant, platform: str, external_id: str, defaults: dict) -> bool:
    """Create or update a connected account, respecting the plan's account limit.

    Reconnecting an existing account always works. A new one is skipped when
    the tenant is at its limit; skipped ones are counted in state["skipped"]
    so the callback can tell the user.
    """
    from apps.tenants.limits import accounts_used

    from ..models import SocialAccount

    existing = SocialAccount.objects.filter(
        tenant=tenant, platform=platform, external_id=external_id
    ).first()
    if existing is None:
        limit = tenant.limit("accounts")
        if limit is not None and accounts_used(tenant) >= limit:
            state["skipped"] = state.get("skipped", 0) + 1
            return False
        acc = SocialAccount.objects.create(tenant=tenant, platform=platform, external_id=external_id,
                                           **defaults)
        from apps.audit.log import A, record
        from apps.tenants.limits import notify_later
        notify_later(tenant)
        record(tenant, A.ACCOUNT_CONNECTED, actor=str(state.get("uid") or ""), platform=platform,
               account=acc.display_name or external_id)
        return True
    for k, v in defaults.items():
        setattr(existing, k, v)
    existing.save()
    return True
