"""Signed outbound webhooks to Orqelo.

Orqelo decides what to do with each event (WhatsApp the owner, email, in-app).

Request: POST ORQELO_WEBHOOK_URL, JSON body = WebhookEvent.payload()
Headers:
    X-Orqelo-Social-Event: <type>
    X-Orqelo-Social-Delivery: <event id>   (use it to drop duplicates)
    X-Orqelo-Social-Signature: t=<unix ts>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>

Verify on the Orqelo side by recomputing v1 over the raw body, comparing in
constant time, and rejecting timestamps older than 5 minutes.

Delivery is at-least-once: retries back off up to WEBHOOK_MAX_ATTEMPTS, and a
beat job re-sends anything still pending.
"""

import hashlib
import hmac
import json
import logging
import time
from datetime import timedelta

import requests
from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.tenants.models import Tenant

from .models import WebhookEvent

log = logging.getLogger(__name__)
TIMEOUT = 10

# Event types
TARGET_PUBLISHED = "post_target.published"
TARGET_FAILED = "post_target.failed"
TARGET_IN_INBOX = "post_target.in_inbox"
ACCOUNT_NEEDS_REAUTH = "account.needs_reauth"


def enabled() -> bool:
    return bool(settings.ORQELO_WEBHOOK_URL and settings.ORQELO_WEBHOOK_SECRET)


def sign(secret: str, body: bytes, ts: int | None = None) -> str:
    ts = int(time.time()) if ts is None else ts
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def emit(tenant: Tenant, type_: str, data: dict) -> WebhookEvent | None:
    """Record an event and send it after the current transaction commits."""
    if not enabled():
        return None
    event = WebhookEvent.objects.create(tenant=tenant, type=type_, data=data)
    transaction.on_commit(lambda: deliver_webhook.delay(str(event.id)))
    return event


# ------------------------------------------------------------- payloads
def target_data(target) -> dict:
    account = target.account
    return {
        "post_id": target.post_id,
        "target_id": target.id,
        "status": target.status,
        "platform": account.platform,
        "account_id": account.id,
        "account_name": account.display_name,
        "caption_preview": (target.caption or "")[:140],
        "scheduled_at": target.publish_at.isoformat() if target.publish_at else None,
        "published_at": target.published_at.isoformat() if target.published_at else None,
        "external_url": target.external_url,
        "error": target.last_error,
    }


def account_data(account) -> dict:
    return {
        "account_id": account.id,
        "platform": account.platform,
        "account_name": account.display_name,
        "status": account.status,
    }


# ------------------------------------------------------------- delivery
def _backoff(attempt: int) -> int:
    return min(30 * 2 ** (attempt - 1), 60 * 60)


@shared_task(bind=True)
def deliver_webhook(self, event_id: str) -> str:
    event = WebhookEvent.objects.select_related("tenant").filter(id=event_id).first()
    if not event or event.delivered_at:
        return "skipped"
    if not enabled():
        return "disabled"

    body = json.dumps(event.payload(), separators=(",", ":")).encode()
    headers = {
        "Content-Type": "application/json",
        "X-Orqelo-Social-Event": event.type,
        "X-Orqelo-Social-Delivery": str(event.id),
        "X-Orqelo-Social-Signature": sign(settings.ORQELO_WEBHOOK_SECRET, body),
    }
    event.attempts += 1
    try:
        resp = requests.post(settings.ORQELO_WEBHOOK_URL, data=body, headers=headers,
                             timeout=TIMEOUT)
        ok = 200 <= resp.status_code < 300
        error = "" if ok else f"HTTP {resp.status_code}: {resp.text[:300]}"
    except requests.RequestException as exc:
        ok, error = False, f"Network error: {exc}"

    if ok:
        event.delivered_at = timezone.now()
        event.last_error = ""
        event.save(update_fields=["attempts", "delivered_at", "last_error"])
        return "delivered"

    event.last_error = error
    event.save(update_fields=["attempts", "last_error"])
    if event.attempts < settings.WEBHOOK_MAX_ATTEMPTS:
        deliver_webhook.apply_async((str(event.id),), countdown=_backoff(event.attempts))
        return "retry"
    log.warning("Webhook %s gave up after %s attempts: %s", event.id, event.attempts, error)
    return "failed"


@shared_task
def resend_pending_webhooks() -> int:
    """Safety net for events whose delivery task was lost (worker restart)."""
    if not enabled():
        return 0
    stale = timezone.now() - timedelta(minutes=10)
    ids = list(
        WebhookEvent.objects.filter(
            delivered_at__isnull=True, created_at__lt=stale,
            attempts__lt=settings.WEBHOOK_MAX_ATTEMPTS,
        ).values_list("id", flat=True)[:500]
    )
    for event_id in ids:
        deliver_webhook.delay(str(event_id))
    return len(ids)
