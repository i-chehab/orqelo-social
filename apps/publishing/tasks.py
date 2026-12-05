"""Publishing pipeline.

dispatch_due_targets (beat, every 30 s)
    claims SCHEDULED targets whose publish_at has passed -> QUEUED, enqueues them.
publish_target
    claims QUEUED/PROCESSING -> PUBLISHING with a conditional UPDATE (no two
    workers publish the same target), calls the adapter, records the outcome.

Double-posting guard: a target stuck in PUBLISHING (worker died mid-call) is
marked FAILED, never retried automatically, because the platform may already
have published it. A human checks and re-schedules.
"""

import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import SocialAccount
from apps.events import webhooks
from apps.posts import activity
from apps.posts.models import PostTarget, PublishAttempt
from apps.tenants.models import publishing_allowed_q

from .adapters import AuthError, DeferError, PermanentError, RetryableError, get_adapter

log = logging.getLogger(__name__)
S = PostTarget.Status
K = PostTarget.ErrorKind

DISPATCH_BATCH = 200
DISPATCH_MAX_BATCHES = 10  # up to 2000 targets per 30-second run
STUCK_AFTER = timedelta(minutes=20)


@shared_task
def dispatch_due_targets() -> int:
    now = timezone.now()

    stuck_error = "Worker stopped mid-publish. Check the platform before re-scheduling."
    with transaction.atomic():
        stuck = list(
            PostTarget.objects.select_for_update(skip_locked=True, of=("self",))
            .select_related("post", "account")
            .filter(status=S.PUBLISHING, updated_at__lt=now - STUCK_AFTER)
        )
        n_stuck = PostTarget.objects.filter(id__in=[t.id for t in stuck]).update(
            status=S.FAILED, last_error=stuck_error, error_kind=PostTarget.ErrorKind.UNCERTAIN, updated_at=now,
        )
        for t in stuck:
            activity.record(t.post, activity.A.FAILED, target=t, error=stuck_error)
    if n_stuck:
        log.warning("Marked %s stuck targets as failed", n_stuck)

    # Several batches per run, so a busy minute (hundreds of posts at 9:00)
    # isn't spread over many 30-second beats. Each batch commits on its own.
    total = 0
    for _ in range(DISPATCH_MAX_BATCHES):
        with transaction.atomic():
            ids = list(
                PostTarget.objects.select_for_update(skip_locked=True)
                .filter(publishing_allowed_q("post__tenant__"), status=S.SCHEDULED, publish_at__lte=now)
                .order_by("publish_at")
                .values_list("id", flat=True)[:DISPATCH_BATCH]
            )
            PostTarget.objects.filter(id__in=ids).update(status=S.QUEUED, updated_at=now)
            for target_id in ids:
                transaction.on_commit(lambda tid=target_id: publish_target.delay(tid))
        total += len(ids)
        if len(ids) < DISPATCH_BATCH:
            break
    return total


def _backoff(attempt: int) -> int:
    return min(30 * 2 ** (attempt - 1), 30 * 60)  # 30 s, 1 m, 2 m ... max 30 m


@shared_task(bind=True)
def publish_target(self, target_id: int) -> str:
    now = timezone.now()
    claimed = PostTarget.objects.filter(
        id=target_id, status__in=[S.QUEUED, S.PROCESSING]
    ).update(status=S.PUBLISHING, updated_at=now)
    if not claimed:
        return "skipped"

    target = PostTarget.objects.select_related("post", "account").get(id=target_id)
    account = target.account
    if account.status != SocialAccount.Status.ACTIVE:
        return _finish_failed(target, f"Account is {account.status}; reconnect it.", K.ACCOUNT)
    # Adapters with refresh tokens (e.g. YouTube) refresh inside publish().
    if account.token_expires_at and account.token_expires_at <= now and not account.refresh_token:
        _flag_reauth(account)
        return _finish_failed(target, "Access token expired; reconnect the account.", K.ACCOUNT)

    adapter = get_adapter(account)
    try:
        result = adapter.publish(target)
    except AuthError as exc:
        _flag_reauth(account)
        return _finish_failed(target, f"Auth error: {exc}", K.ACCOUNT)
    except PermanentError as exc:
        return _finish_failed(target, str(exc), K.CONTENT)
    except DeferError as exc:
        # Back to the schedule; the dispatcher picks it up when the quota frees.
        target.publish_at = timezone.now() + timedelta(seconds=exc.retry_in)
        _save(target, S.SCHEDULED, last_error=str(exc))
        _log(target, "deferred", f"until {target.publish_at.isoformat()}: {exc}")
        return "deferred"
    except RetryableError as exc:
        target.attempts += 1
        if target.attempts >= settings.PUBLISH_MAX_ATTEMPTS:
            return _finish_failed(target, f"Gave up after {target.attempts} attempts: {exc}", K.GAVE_UP)
        delay = _backoff(target.attempts)
        _save(target, S.QUEUED, last_error=str(exc))
        _log(target, "retry", f"in {delay}s: {exc}")
        publish_target.apply_async((target.id,), countdown=delay)
        return "retry"
    except Exception as exc:  # bug in adapter: fail loudly, don't loop
        log.exception("Adapter crashed on target %s", target.id)
        return _finish_failed(target, f"Internal error: {exc!r}", K.INTERNAL)

    target.state = result.state
    if result.status == "processing":
        _save(target, S.PROCESSING)
        _log(target, "processing", f"poll in {result.retry_in}s")
        publish_target.apply_async((target.id,), countdown=result.retry_in)
        return "processing"

    target.external_post_id = result.external_post_id
    target.external_url = result.external_url
    target.published_at = timezone.now()
    if result.status == "inbox":
        _save(target, S.IN_INBOX, last_error="")
        _log(target, "inbox", result.external_post_id)
        _notify(target, webhooks.TARGET_IN_INBOX)
        activity.record(target.post, activity.A.IN_INBOX, target=target)
        return "inbox"
    _save(target, S.PUBLISHED, last_error="")
    _log(target, "published", result.external_post_id)
    _notify(target, webhooks.TARGET_PUBLISHED)
    activity.record(target.post, activity.A.PUBLISHED, target=target, url=target.external_url,
                    **({"note": result.note} if result.note else {}))
    return "published"


# ------------------------------------------------------------- maintenance
@shared_task
def token_health_sweep() -> int:
    """Flag accounts whose token has expired and can't be refreshed, so the UI
    asks the user to reconnect before a scheduled post fails on it."""
    expired = SocialAccount.objects.select_related("tenant").filter(
        status=SocialAccount.Status.ACTIVE,
        token_expires_at__lte=timezone.now(),
        refresh_token="",
    )
    n = 0
    for account in expired:
        _flag_reauth(account)
        n += 1
    return n


@shared_task
def cleanup_orphan_media() -> int:
    """Delete uploads that never got attached to a post."""
    from apps.posts import storage
    from apps.posts.models import MediaAsset

    cutoff = timezone.now() - timedelta(days=settings.MEDIA_ORPHAN_DAYS)
    orphans = MediaAsset.objects.filter(created_at__lt=cutoff, postmedia__isnull=True)
    removed = 0
    for asset in orphans.iterator():
        try:
            storage.delete(asset.storage_key)
            if asset.thumbnail_key:
                storage.delete(asset.thumbnail_key)
        except Exception:
            log.warning("Could not delete media object %s; will retry next run", asset.storage_key)
            continue
        asset.delete()
        removed += 1
    # Direct uploads that were never completed.
    from apps.posts.models import PendingUpload
    for pending in PendingUpload.objects.filter(expires_at__lt=timezone.now()).iterator():
        try:
            storage.delete(pending.storage_key)
        except Exception:
            log.warning("Could not delete pending upload %s; will retry next run", pending.storage_key)
            continue
        pending.delete()
        removed += 1
    return removed


# ---------------------------------------------------------------- helpers
def _save(target: PostTarget, status: str, **fields) -> None:
    target.status = status
    if status != S.FAILED:
        target.error_kind = ""
    for k, v in fields.items():
        setattr(target, k, v)
    target.save()


def _log(target: PostTarget, outcome: str, detail: str) -> None:
    PublishAttempt.objects.create(target=target, outcome=outcome, detail=detail[:5000])


def _finish_failed(target: PostTarget, error: str, kind: str = "") -> str:
    target.error_kind = kind
    _save(target, S.FAILED, last_error=error)
    _log(target, "failed", error)
    _notify(target, webhooks.TARGET_FAILED)
    activity.record(target.post, activity.A.FAILED, target=target, error=error[:500])
    return "failed"


def _notify(target: PostTarget, event_type: str) -> None:
    try:
        webhooks.emit(target.post.tenant, event_type, webhooks.target_data(target))
    except Exception:  # never let a notification break publishing
        log.exception("Could not record webhook %s for target %s", event_type, target.id)


def _flag_reauth(account: SocialAccount) -> None:
    """Mark an account as needing reconnect; notify once per transition."""
    changed = SocialAccount.objects.filter(
        id=account.id, status=SocialAccount.Status.ACTIVE
    ).update(status=SocialAccount.Status.NEEDS_REAUTH, updated_at=timezone.now())
    if changed:
        account.status = SocialAccount.Status.NEEDS_REAUTH
        try:
            webhooks.emit(account.tenant, webhooks.ACCOUNT_NEEDS_REAUTH, webhooks.account_data(account))
        except Exception:
            log.exception("Could not record needs_reauth webhook for account %s", account.id)
