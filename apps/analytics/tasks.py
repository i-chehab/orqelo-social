import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from apps.posts.models import PostTarget
from apps.publishing.adapters import AuthError, PermanentError, RetryableError

from .fetchers import get_fetcher
from .models import PostMetric

log = logging.getLogger(__name__)

# (snapshot kind, earliest age, latest age). The window lets missed runs catch up.
WINDOWS = [
    (PostMetric.Kind.DAY1, timedelta(days=1), timedelta(days=3)),
    (PostMetric.Kind.DAY7, timedelta(days=7), timedelta(days=10)),
]
BATCH = 200


@shared_task
def collect_metrics() -> int:
    """Hourly: take the 1-day and 7-day snapshots that are due."""
    if not settings.ANALYTICS_ENABLED:
        return 0
    now = timezone.now()
    saved = 0
    for kind, min_age, max_age in WINDOWS:
        due = (
            PostTarget.objects.select_related("account", "post")
            .filter(status=PostTarget.Status.PUBLISHED,
                    published_at__lte=now - min_age, published_at__gt=now - max_age)
            .exclude(external_post_id="")
            .exclude(metrics__kind=kind)
            .order_by("published_at")[:BATCH]
        )
        for target in due:
            if capture(target, kind):
                saved += 1
    return saved


def capture(target: PostTarget, kind: str) -> PostMetric | None:
    fetch = get_fetcher(target.account.platform)
    if fetch is None or target.account.status != "active":
        return None
    try:
        metrics = fetch(target)
    except (AuthError, PermanentError) as exc:
        log.info("Metrics skipped for target %s: %s", target.id, exc)
        return None
    except RetryableError as exc:
        log.info("Metrics for target %s will retry: %s", target.id, exc)
        return None
    except Exception:
        log.exception("Metrics fetch crashed for target %s", target.id)
        return None
    if metrics is None:
        return None
    obj, _ = PostMetric.objects.update_or_create(target=target, kind=kind, defaults={"metrics": metrics})
    return obj


@shared_task
def monthly_reports() -> int:
    """On the 1st (in each workspace's time zone), make last month's report
    for workspaces that asked for one. Runs hourly, so it's idempotent."""
    import logging

    from apps.tenants.models import Tenant

    from . import reports
    from .api import tenant_tz
    from .models import Report

    made = 0
    for tenant in Tenant.objects.filter(is_active=True).exclude(monthly_report_language=""):
        tz, _ = tenant_tz(tenant)
        today = timezone.now().astimezone(tz).date()
        if today.day != 1:
            continue
        month = reports.previous_month(today)
        if Report.objects.filter(tenant=tenant, month=month, created_by="").exists():
            continue
        try:
            reports.create(tenant, month, tenant.monthly_report_language)
            made += 1
        except Exception:
            logging.getLogger(__name__).exception("Monthly report failed for tenant %s", tenant.id)
    return made
