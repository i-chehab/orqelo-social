import logging

from django.db import transaction

from .models import AuditEvent

log = logging.getLogger(__name__)
A = AuditEvent.Action


def record(tenant, action: str, user=None, actor: str = "", actor_name: str = "", **detail) -> None:
    """Never breaks the caller: a failure is logged and swallowed."""
    try:
        with transaction.atomic():
            AuditEvent.objects.create(
                tenant=tenant, action=action,
                actor=getattr(user, "user_id", "") or actor or "",
                actor_name=(getattr(user, "user_name", "") or actor_name or "")[:150],
                detail={k: v for k, v in detail.items() if v not in (None, "", [], {})},
            )
    except Exception:
        log.exception("Could not record %s audit event", action)
