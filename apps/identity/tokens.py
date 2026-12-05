"""Access tokens (short JWTs) and refresh tokens (rotating, in a cookie)."""

import hashlib
import secrets
from datetime import timedelta

import jwt
from django.conf import settings
from django.utils import timezone

from .models import RefreshToken, User

ISSUER = "social-studio"


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def access_token(user: User, tenant) -> str:
    now = timezone.now()
    claims = {
        "iss": ISSUER, "sub": str(user.id), "tid": tenant.external_id if tenant else None,
        "tv": user.token_version, "iat": int(now.timestamp()),
        "exp": int((now + settings.STUDIO_ACCESS_TTL).timestamp()),
    }
    return jwt.encode(claims, settings.STUDIO_JWT_KEY, algorithm="HS256")


def decode_access(token: str) -> dict:
    return jwt.decode(token, settings.STUDIO_JWT_KEY, algorithms=["HS256"], issuer=ISSUER,
                      leeway=timedelta(seconds=10), options={"require": ["exp", "sub", "iss", "tv"]})


def new_refresh(user: User, tenant, user_agent: str = "", family: str | None = None) -> str:
    raw = secrets.token_urlsafe(48)
    RefreshToken.objects.create(
        user=user, token_hash=sha(raw), family=family or secrets.token_hex(16), tenant=tenant,
        user_agent=(user_agent or "")[:200], expires_at=timezone.now() + settings.STUDIO_REFRESH_TTL,
    )
    return raw


class RefreshError(Exception):
    pass


def rotate(raw: str, user_agent: str = "") -> tuple[User, object, str]:
    """Use a refresh token: returns (user, tenant, new raw token)."""
    now = timezone.now()
    row = RefreshToken.objects.select_related("user", "tenant").filter(token_hash=sha(raw or "")).first()
    if row is None:
        raise RefreshError("Unknown session.")
    if row.revoked_at or row.used_at:
        # Reuse of a rotated token: someone else may hold it. End the family.
        RefreshToken.objects.filter(family=row.family, revoked_at__isnull=True).update(revoked_at=now)
        raise RefreshError("Session ended. Sign in again.")
    if row.expires_at <= now or not row.user.is_active:
        raise RefreshError("Session expired. Sign in again.")
    RefreshToken.objects.filter(id=row.id).update(used_at=now)
    return row.user, row.tenant, new_refresh(row.user, row.tenant, user_agent, family=row.family)


def revoke_family(raw: str) -> None:
    row = RefreshToken.objects.filter(token_hash=sha(raw or "")).first()
    if row:
        RefreshToken.objects.filter(family=row.family, revoked_at__isnull=True).update(revoked_at=timezone.now())


def revoke_all(user: User) -> None:
    RefreshToken.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=timezone.now())
    User.objects.filter(id=user.id).update(token_version=user.token_version + 1)
    user.token_version += 1
