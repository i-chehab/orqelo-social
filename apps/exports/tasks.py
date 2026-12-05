import logging

from celery import shared_task
from django.utils import timezone

from apps.posts import storage

from .models import WorkspaceExport

log = logging.getLogger(__name__)
S = WorkspaceExport.Status


@shared_task(time_limit=3 * 60 * 60, soft_time_limit=3 * 60 * 60 - 60, acks_late=True)
def build_export(export_id: int) -> str:
    from .build import build

    # Claim it once, even if the task is delivered twice.
    if not WorkspaceExport.objects.filter(id=export_id, status=S.PENDING).update(status=S.RUNNING):
        return "skipped"
    export = WorkspaceExport.objects.select_related("tenant").get(id=export_id)
    try:
        build(export)
    except Exception as exc:
        log.exception("Export %s failed", export_id)
        export.status, export.error = S.FAILED, str(exc)[:500]
        export.finished_at = timezone.now()
        export.save(update_fields=["status", "error", "finished_at"])
        return "failed"
    export.status, export.finished_at = S.READY, timezone.now()
    export.save(update_fields=["status", "storage_key", "size_bytes", "finished_at", "expires_at"])
    return "ready"


@shared_task
def expire_exports() -> int:
    """Delete export files after a week; keep the row (as expired) for the record."""
    n = 0
    for e in WorkspaceExport.objects.filter(status=S.READY, expires_at__lt=timezone.now()):
        try:
            storage.delete(e.storage_key)
        except Exception:
            log.warning("Could not delete export %s; will retry", e.storage_key)
            continue
        WorkspaceExport.objects.filter(id=e.id).update(status=S.EXPIRED, storage_key="")
        n += 1
    return n
