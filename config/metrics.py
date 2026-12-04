"""Prometheus metrics, worked out from the database on each scrape.

Reading the database (not in-process counters) keeps the numbers right across
gunicorn workers, Celery workers and restarts. Each scrape runs a handful of
indexed aggregate queries.

GET /metrics with Authorization: Bearer <METRICS_TOKEN>. Unset token = 404, so
the endpoint doesn't exist until you turn it on.
"""

import hmac
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Min
from django.http import HttpResponse, HttpResponseNotFound
from django.utils import timezone
from django.views.decorators.http import require_GET

PREFIX = "orqelo_social"


def _line(name: str, value, labels: dict | None = None) -> str:
    if labels:
        inner = ",".join(f'{k}="{_esc(v)}"' for k, v in sorted(labels.items()))
        return f"{PREFIX}_{name}{{{inner}}} {value}"
    return f"{PREFIX}_{name} {value}"


def _esc(v) -> str:
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _metric(out: list, name: str, kind: str, help_: str, samples: list[tuple]) -> None:
    out.append(f"# HELP {PREFIX}_{name} {help_}")
    out.append(f"# TYPE {PREFIX}_{name} {kind}")
    for labels, value in samples:
        out.append(_line(name, value, labels))


def collect() -> str:
    from apps.accounts.models import SocialAccount
    from apps.events.models import WebhookEvent
    from apps.posts.models import PostTarget

    now = timezone.now()
    S = PostTarget.Status
    out: list[str] = []

    by_status = dict(PostTarget.objects.values_list("status").annotate(n=Count("id")))
    _metric(out, "targets", "gauge", "Post targets by status.",
            [({"status": s}, by_status.get(s, 0)) for s in S.values])

    oldest_due = PostTarget.objects.filter(
        status=S.SCHEDULED, publish_at__lte=now, post__tenant__is_active=True,
    ).aggregate(t=Min("publish_at"))["t"]
    _metric(out, "dispatch_lag_seconds", "gauge",
            "Age of the oldest scheduled target that is due but not yet picked up (0 = none).",
            [(None, int((now - oldest_due).total_seconds()) if oldest_due else 0)])

    queued_since = PostTarget.objects.filter(status=S.QUEUED).aggregate(t=Min("updated_at"))["t"]
    _metric(out, "queue_wait_seconds", "gauge",
            "How long the oldest queued target has waited for a worker (0 = none).",
            [(None, int((now - queued_since).total_seconds()) if queued_since else 0)])

    day = now - timedelta(hours=24)
    recent = dict(
        PostTarget.objects.filter(status__in=[S.PUBLISHED, S.IN_INBOX], published_at__gte=day)
        .values_list("account__platform").annotate(n=Count("id")))
    failed = dict(
        PostTarget.objects.filter(status=S.FAILED, updated_at__gte=day)
        .values_list("account__platform").annotate(n=Count("id")))
    platforms = sorted(set(recent) | set(failed) | set(
        SocialAccount.objects.values_list("platform", flat=True).distinct()))
    _metric(out, "published_24h", "gauge", "Targets published (or sent to inbox) in the last 24 hours.",
            [({"platform": p}, recent.get(p, 0)) for p in platforms])
    _metric(out, "failed_24h", "gauge", "Targets that failed in the last 24 hours.",
            [({"platform": p}, failed.get(p, 0)) for p in platforms])

    acc = SocialAccount.objects.values_list("platform", "status").annotate(n=Count("id"))
    _metric(out, "accounts", "gauge", "Connected accounts by platform and status.",
            [({"platform": p, "status": s}, n) for p, s, n in acc])

    pending = WebhookEvent.objects.filter(delivered_at__isnull=True)
    stats = pending.aggregate(n=Count("id"), oldest=Min("created_at"))
    _metric(out, "webhooks_pending", "gauge", "Webhook events not yet delivered to Orqelo.",
            [(None, stats["n"])])
    _metric(out, "webhooks_pending_oldest_seconds", "gauge",
            "Age of the oldest undelivered webhook event (0 = none).",
            [(None, int((now - stats["oldest"]).total_seconds()) if stats["oldest"] else 0)])
    gave_up = pending.filter(attempts__gte=settings.WEBHOOK_MAX_ATTEMPTS).count()
    _metric(out, "webhooks_given_up", "gauge",
            "Undelivered webhook events that used up their retries.", [(None, gave_up)])

    return "\n".join(out) + "\n"


@require_GET
def metrics_view(request):
    token = settings.METRICS_TOKEN
    if not token:
        return HttpResponseNotFound()
    header = request.headers.get("Authorization", "")
    sent = header[7:] if header.startswith("Bearer ") else ""
    if not hmac.compare_digest(sent.encode(), token.encode()):
        return HttpResponse(status=401)
    return HttpResponse(collect(), content_type="text/plain; version=0.0.4; charset=utf-8")
