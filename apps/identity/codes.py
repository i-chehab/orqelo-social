"""One-time codes and links. Only hashes are stored; each is single use."""

import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import OneTimeCode
from .tokens import sha

P = OneTimeCode.Purpose
TTL = {
    P.VERIFY_EMAIL: timedelta(days=3), P.RESET_PASSWORD: timedelta(hours=1),
    P.MAGIC_LINK: timedelta(minutes=15), P.PHONE: timedelta(minutes=10),
    P.LOGIN_HANDOFF: timedelta(minutes=2),
}
MAX_ATTEMPTS = 5


def _phone_hash(phone: str, code: str) -> str:
    return hmac.new(settings.STUDIO_JWT_KEY.encode(), f"{phone}:{code}".encode(), "sha256").hexdigest()


def issue_link(purpose: str, target: str, user=None) -> str:
    """A long random token for links (email verify, reset, magic link, hand-off)."""
    raw = secrets.token_urlsafe(32)
    OneTimeCode.objects.filter(purpose=purpose, target=target, used_at__isnull=True).update(used_at=timezone.now())
    OneTimeCode.objects.create(purpose=purpose, target=target, user=user, code_hash=sha(raw),
                               expires_at=timezone.now() + TTL[purpose])
    return raw


def use_link(purpose: str, raw: str) -> OneTimeCode | None:
    now = timezone.now()
    row = OneTimeCode.objects.select_related("user").filter(
        purpose=purpose, code_hash=sha(raw or ""), used_at__isnull=True, expires_at__gt=now).first()
    if row is None:
        return None
    if not OneTimeCode.objects.filter(id=row.id, used_at__isnull=True).update(used_at=now):
        return None  # used by a parallel request
    return row


def issue_phone_code(phone: str) -> str:
    code = f"{secrets.randbelow(10 ** 6):06d}"
    OneTimeCode.objects.filter(purpose=P.PHONE, target=phone, used_at__isnull=True).update(used_at=timezone.now())
    OneTimeCode.objects.create(purpose=P.PHONE, target=phone, code_hash=_phone_hash(phone, code),
                               expires_at=timezone.now() + TTL[P.PHONE])
    return code


def check_phone_code(phone: str, code: str) -> bool:
    now = timezone.now()
    row = OneTimeCode.objects.filter(purpose=P.PHONE, target=phone, used_at__isnull=True,
                                     expires_at__gt=now).order_by("-created_at").first()
    if row is None or row.attempts >= MAX_ATTEMPTS:
        return False
    if hmac.compare_digest(row.code_hash, _phone_hash(phone, (code or "").strip())):
        return bool(OneTimeCode.objects.filter(id=row.id, used_at__isnull=True).update(used_at=now))
    OneTimeCode.objects.filter(id=row.id).update(attempts=row.attempts + 1)
    return False


def recent_sends(purpose: str, target: str, minutes: int) -> int:
    since = timezone.now() - timedelta(minutes=minutes)
    return OneTimeCode.objects.filter(purpose=purpose, target=target, created_at__gte=since).count()
