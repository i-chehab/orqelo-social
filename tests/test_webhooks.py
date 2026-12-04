import hashlib
import hmac
import json
from datetime import timedelta
from unittest import mock

import pytest
import responses
from django.utils import timezone

from apps.accounts.models import SocialAccount
from apps.events import webhooks
from apps.events.models import WebhookEvent
from apps.posts.models import Post, PostMedia, PostTarget
from apps.publishing import tasks
from apps.publishing.adapters import AuthError, PermanentError, PublishResult
from apps.tenants.models import Tenant

HOOK = "https://orqelo.example.com/hooks/social"
SECRET = "whsec_test"


@pytest.fixture
def hooks_on(settings):
    settings.ORQELO_WEBHOOK_URL = HOOK
    settings.ORQELO_WEBHOOK_SECRET = SECRET
    settings.WEBHOOK_MAX_ATTEMPTS = 3


@pytest.fixture
def target(tenant, ig_account, image):
    post = Post.objects.create(tenant=tenant, created_by="u", caption="Winter blend")
    PostMedia.objects.create(post=post, asset=image, position=0)
    return PostTarget.objects.create(post=post, account=ig_account, status=PostTarget.Status.QUEUED,
                                     publish_at=timezone.now())


def run(target, result=None, exc=None):
    adapter = mock.Mock()
    if exc:
        adapter.publish.side_effect = exc
    else:
        adapter.publish.return_value = result
    with mock.patch.object(tasks, "get_adapter", return_value=adapter), \
         mock.patch.object(webhooks.deliver_webhook, "delay") as delay:
        tasks.publish_target(target.id)
    return delay


@pytest.mark.django_db(transaction=True)
def test_published_emits_event(hooks_on, target):
    delay = run(target, PublishResult(status="published", external_post_id="M1",
                                      external_url="https://instagram.com/p/x"))
    ev = WebhookEvent.objects.get()
    assert ev.type == "post_target.published"
    assert ev.data["platform"] == "instagram" and ev.data["external_url"] == "https://instagram.com/p/x"
    assert ev.data["caption_preview"] == "Winter blend"
    delay.assert_called_once_with(str(ev.id))  # sent after commit


@pytest.mark.django_db(transaction=True)
def test_failure_and_reauth_emit_events(hooks_on, target):
    run(target, exc=AuthError("token revoked"))
    types = sorted(WebhookEvent.objects.values_list("type", flat=True))
    assert types == ["account.needs_reauth", "post_target.failed"]
    failed = WebhookEvent.objects.get(type="post_target.failed")
    assert "token revoked" in failed.data["error"]


@pytest.mark.django_db(transaction=True)
def test_reauth_notified_once(hooks_on, target, tenant, ig_account, image):
    run(target, exc=AuthError("x"))
    second = Post.objects.create(tenant=tenant, created_by="u")
    PostMedia.objects.create(post=second, asset=image, position=0)
    t2 = PostTarget.objects.create(post=second, account=ig_account, status=PostTarget.Status.QUEUED)
    SocialAccount.objects.filter(id=ig_account.id).update(status="active")  # user reconnected
    run(t2, exc=AuthError("x"))
    assert WebhookEvent.objects.filter(type="account.needs_reauth").count() == 2
    tasks.token_health_sweep()  # already flagged: no extra event
    assert WebhookEvent.objects.filter(type="account.needs_reauth").count() == 2


@pytest.mark.django_db(transaction=True)
def test_no_events_when_disabled(target, settings):
    settings.ORQELO_WEBHOOK_URL = ""
    run(target, exc=PermanentError("bad"))
    assert not WebhookEvent.objects.exists()


@pytest.mark.django_db
@responses.activate
def test_delivery_is_signed(hooks_on, tenant):
    ev = WebhookEvent.objects.create(tenant=tenant, type="post_target.failed", data={"a": 1})
    call = responses.post(HOOK, status=204)
    assert webhooks.deliver_webhook(str(ev.id)) == "delivered"

    req = call.calls[0].request
    h = req.headers
    assert h["X-Webhook-Event-Type"] == "post_target.failed"
    assert h["X-Webhook-Event-Id"] == str(ev.id)
    assert "X-Webhook-Signature-V2-Previous" not in h
    parts = dict(p.split("=", 1) for p in h["X-Webhook-Signature-V2"].split(","))
    assert parts["t"] == h["X-Webhook-Timestamp"]
    expected = hmac.new(SECRET.encode(), f"{parts['t']}.".encode() + req.body,
                        hashlib.sha256).hexdigest()
    assert hmac.compare_digest(parts["v2"], expected)
    body = json.loads(req.body)
    assert body["tenant_id"] == "t1" and body["data"] == {"a": 1}
    ev.refresh_from_db()
    assert ev.delivered_at and ev.attempts == 1
    assert webhooks.deliver_webhook(str(ev.id)) == "skipped"  # not sent twice


@pytest.mark.django_db
@responses.activate
def test_delivery_retries_then_gives_up(hooks_on, tenant):
    ev = WebhookEvent.objects.create(tenant=tenant, type="x", data={})
    responses.post(HOOK, status=500)
    with mock.patch.object(webhooks.deliver_webhook, "apply_async") as again:
        assert webhooks.deliver_webhook(str(ev.id)) == "retry"
        again.assert_called_once_with((str(ev.id),), countdown=30)
        assert webhooks.deliver_webhook(str(ev.id)) == "retry"
        assert webhooks.deliver_webhook(str(ev.id)) == "failed"
    ev.refresh_from_db()
    assert ev.attempts == 3 and "HTTP 500" in ev.last_error and ev.delivered_at is None


@pytest.mark.django_db
def test_resend_pending(hooks_on, tenant):
    old = WebhookEvent.objects.create(tenant=tenant, type="x", data={})
    WebhookEvent.objects.filter(id=old.id).update(created_at=timezone.now() - timedelta(hours=1))
    WebhookEvent.objects.create(tenant=tenant, type="fresh", data={})
    with mock.patch.object(webhooks.deliver_webhook, "delay") as delay:
        assert webhooks.resend_pending_webhooks() == 1
    delay.assert_called_once_with(str(old.id))


@pytest.mark.django_db
@responses.activate
def test_retry_keeps_event_id_new_delivery_id(hooks_on, tenant):
    ev = WebhookEvent.objects.create(tenant=tenant, type="x", data={})
    responses.post(HOOK, status=500)
    with mock.patch.object(webhooks.deliver_webhook, "apply_async"):
        webhooks.deliver_webhook(str(ev.id))
        webhooks.deliver_webhook(str(ev.id))
    first, second = (c.request.headers for c in responses.calls[:2])
    assert first["X-Webhook-Event-Id"] == second["X-Webhook-Event-Id"] == str(ev.id)
    assert first["X-Webhook-Delivery-Id"] != second["X-Webhook-Delivery-Id"]


@pytest.mark.django_db
@responses.activate
def test_rotation_signs_with_both_secrets(hooks_on, tenant, settings):
    settings.ORQELO_WEBHOOK_SECRET_PREVIOUS = "old-secret"
    ev = WebhookEvent.objects.create(tenant=tenant, type="x", data={})
    call = responses.post(HOOK, status=204)
    webhooks.deliver_webhook(str(ev.id))
    h, body = call.calls[0].request.headers, call.calls[0].request.body
    prev = dict(p.split("=", 1) for p in h["X-Webhook-Signature-V2-Previous"].split(","))
    assert prev["v2"] == hmac.new(b"old-secret", f"{prev['t']}.".encode() + body,
                                  hashlib.sha256).hexdigest()


@pytest.mark.django_db
@responses.activate
def test_numeric_tenant_id_sent_as_number(hooks_on):
    t = Tenant.objects.create(external_id="4821", name="Acme")
    ev = WebhookEvent.objects.create(tenant=t, type="x", data={})
    call = responses.post(HOOK, status=204)
    webhooks.deliver_webhook(str(ev.id))
    assert json.loads(call.calls[0].request.body)["tenant_id"] == 4821
