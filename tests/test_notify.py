from datetime import timedelta
from unittest import mock

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Platform, SocialAccount
from apps.billing.logic import sweep
from apps.events.models import WebhookEvent
from apps.events.webhooks import emit
from apps.identity import messaging
from apps.identity.models import Membership, User
from apps.posts.models import Post, PostTarget
from apps.publishing import tasks
from apps.publishing.adapters import PermanentError
from apps.tenants.models import Tenant

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def sync_mail(settings, django_capture_on_commit_callbacks):
    settings.STUDIO_APP_URL = "https://app.example.com"
    settings.ORQELO_WEBHOOK_URL, settings.ORQELO_WEBHOOK_SECRET = "https://o.example.com/h", "s"
    from django.core.cache import cache
    cache.clear()
    with mock.patch.object(messaging.deliver_email, "delay", side_effect=lambda *a: messaging.deliver_email(*a)), \
         mock.patch("apps.events.webhooks.deliver_webhook.delay"):
        yield


@pytest.fixture
def ws():
    t = Tenant.objects.create(external_id="ws_1", source="studio", name="Acme")
    people = {}
    for email, role, loc in [("owner@a.com", "owner", "en"), ("admin@a.com", "admin", "ar"),
                             ("ed@a.com", "editor", "en"), ("view@a.com", "viewer", "en")]:
        u = User.objects.create(email=email, name=email.split("@")[0], locale=loc)
        Membership.objects.create(user=u, tenant=t, role=role)
        people[role] = u
    return t, people


def to(m):
    return m.to[0]


def test_failed_post_emails_managers_and_author_once(ws, django_capture_on_commit_callbacks):
    t, p = ws
    accs = [SocialAccount.objects.create(tenant=t, platform=Platform.LINKEDIN, external_id=f"u{i}",
                                         display_name=f"Acme LI {i}", access_token="x") for i in range(2)]
    post = Post.objects.create(tenant=t, created_by=str(p["editor"].id), caption="Fresh bread today")
    targets = [PostTarget.objects.create(post=post, account=a, status="queued", publish_at=timezone.now())
               for a in accs]
    with django_capture_on_commit_callbacks(execute=True), \
         mock.patch("apps.publishing.adapters.linkedin.LinkedInAdapter.publish", side_effect=PermanentError("Too long")):
        for tg in targets:
            tasks.publish_target(tg.id)
    assert sorted(to(m) for m in mail.outbox) == ["admin@a.com", "ed@a.com", "owner@a.com"]  # once, not twice
    en = next(m for m in mail.outbox if to(m) == "owner@a.com")
    assert "didn't go out in Acme" in en.subject and "Fresh bread today" in en.body and "Too long" in en.body
    assert f"/posts?open={post.id}" in en.body
    ar = next(m for m in mail.outbox if to(m) == "admin@a.com")
    assert "لم يُنشر" in ar.subject
    assert not WebhookEvent.objects.exists()  # studio workspaces don't call Orqelo


def test_approval_emails_and_prefs(ws, django_capture_on_commit_callbacks):
    t, p = ws
    data = {"post_id": 5, "author_id": str(p["editor"].id), "author_name": "ed", "caption_preview": "Eid sale",
            "approver_name": "owner", "note": "Fix the price"}
    p["admin"].email_prefs = {"approvals": False}
    p["admin"].save()
    with django_capture_on_commit_callbacks(execute=True):
        emit(t, "post.approval_requested", data)
    assert [to(m) for m in mail.outbox] == ["owner@a.com"]
    assert "ed sent a post for approval" in mail.outbox[0].subject
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        emit(t, "post.rejected", data)
    assert [to(m) for m in mail.outbox] == ["ed@a.com"] and "Fix the price" in mail.outbox[0].body


def test_trial_reminder_and_end(ws, django_capture_on_commit_callbacks):
    t, p = ws
    now = timezone.now()
    t.plan_status, t.trial_ends_at = "trial", now + timedelta(days=2, hours=1)
    t.save()
    with django_capture_on_commit_callbacks(execute=True):
        assert sweep(now)["reminded"] == 1
        assert sweep(now)["reminded"] == 0  # once
    assert [to(m) for m in mail.outbox] == ["owner@a.com"] and "ends in 3 days" in mail.outbox[0].subject
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        sweep(now + timedelta(days=3))
    assert [to(m) for m in mail.outbox] == ["owner@a.com"] and "now on the free plan" in mail.outbox[0].subject
    body = mail.outbox[0].body
    assert "free trial has ended" in body and "connected accounts: 2" in body and "no AI captions" in body


def test_orqelo_tenants_still_get_webhooks(tenant, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        emit(tenant, "account.needs_reauth", {"account_name": "x"})
    assert WebhookEvent.objects.count() == 1 and not mail.outbox


def test_prefs_api(ws):
    t, p = ws
    from apps.identity.tokens import access_token
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token(p['owner'], t)}")
    r = c.patch("/api/v1/auth/me/", {"email_prefs": {"problems": False, "nope": True}}, format="json").json()
    assert r["email_prefs"] == {"problems": False, "approvals": True, "plan": True}
