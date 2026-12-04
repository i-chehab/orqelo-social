import logging

from celery import shared_task

from .models import Tenant

log = logging.getLogger(__name__)


@shared_task(acks_late=True)
def delete_tenant(tenant_pk: int) -> dict:
    """Revoke every connection, delete media files, then all of the tenant's rows.

    Safe to run again: each step only touches what is still there."""
    from apps.accounts.lifecycle import disconnect_all
    from apps.accounts.models import SocialAccount
    from apps.posts import storage
    from apps.posts.models import MediaAsset

    tenant = Tenant.objects.filter(id=tenant_pk).first()
    if tenant is None:
        return {"deleted": False}
    if tenant.is_active:  # resumed after the delete call; don't delete
        log.warning("Tenant %s is active again; skipping deletion", tenant.external_id)
        return {"deleted": False}

    revokes = disconnect_all(SocialAccount.objects.filter(tenant=tenant))
    files, failed = 0, 0
    for asset in MediaAsset.objects.filter(tenant=tenant).only("id", "storage_key"):
        try:
            storage.delete(asset.storage_key)
            files += 1
        except Exception:
            failed += 1
            log.exception("Could not delete media %s of tenant %s", asset.storage_key, tenant.external_id)
    tenant.delete()  # cascades: posts, targets, activity, media rows, events, usage, slots, metrics
    log.info("Deleted tenant %s: revokes=%s files=%s failed_files=%s",
             tenant.external_id, revokes, files, failed)
    return {"deleted": True, "revokes": revokes, "files": files, "failed_files": failed}
