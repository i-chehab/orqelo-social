from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import SocialAccount
from apps.events.models import WebhookEvent
from apps.posts.models import Post, PostTarget

pytestmark = pytest.mark.django_db
S = PostTarget.Status


def test_metrics_off_without_token(client, settings):
    settings.METRICS_TOKEN = ""
    assert client.get("/metrics").status_code == 404


def test_metrics_needs_token(client, settings):
    settings.METRICS_TOKEN = "m"
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", HTTP_AUTHORIZATION="Bearer x").status_code == 401


def value(text, line_start):
    for line in text.splitlines():
        if line.startswith(line_start + " "):
            return float(line.rsplit(" ", 1)[1])
    raise AssertionError(f"{line_start} not in metrics")


def test_metrics_values(client, settings, tenant, ig_account, li_account):
    settings.METRICS_TOKEN = "m"
    now = timezone.now()
    post = Post.objects.create(tenant=tenant, created_by="u1", caption="c")
    PostTarget.objects.create(post=post, account=ig_account, status=S.SCHEDULED,
                              publish_at=now - timedelta(minutes=5))
    PostTarget.objects.create(post=post, account=li_account, status=S.PUBLISHED, published_at=now)
    SocialAccount.objects.filter(id=li_account.id).update(status="needs_reauth")
    ev = WebhookEvent.objects.create(tenant=tenant, type="x", data={})
    WebhookEvent.objects.filter(id=ev.id).update(created_at=now - timedelta(minutes=2),
                                                 attempts=settings.WEBHOOK_MAX_ATTEMPTS)

    r = client.get("/metrics", HTTP_AUTHORIZATION="Bearer m")
    assert r.status_code == 200 and r["Content-Type"].startswith("text/plain; version=0.0.4")
    t = r.content.decode()
    assert value(t, 'orqelo_social_targets{status="scheduled"}') == 1
    assert value(t, 'orqelo_social_targets{status="failed"}') == 0
    assert 290 <= value(t, "orqelo_social_dispatch_lag_seconds") <= 400
    assert value(t, 'orqelo_social_published_24h{platform="linkedin"}') == 1
    assert value(t, 'orqelo_social_published_24h{platform="instagram"}') == 0
    assert value(t, 'orqelo_social_accounts{platform="linkedin",status="needs_reauth"}') == 1
    assert value(t, "orqelo_social_webhooks_pending") == 1
    assert value(t, "orqelo_social_webhooks_given_up") == 1
    assert value(t, "orqelo_social_webhooks_pending_oldest_seconds") >= 110
    assert "# TYPE orqelo_social_targets gauge" in t


def test_suspended_tenant_not_counted_as_lag(client, settings, tenant, ig_account):
    settings.METRICS_TOKEN = "m"
    post = Post.objects.create(tenant=tenant, created_by="u1", caption="c")
    PostTarget.objects.create(post=post, account=ig_account, status=S.SCHEDULED,
                              publish_at=timezone.now() - timedelta(hours=1))
    tenant.is_active = False
    tenant.save()
    t = client.get("/metrics", HTTP_AUTHORIZATION="Bearer m").content.decode()
    assert value(t, "orqelo_social_dispatch_lag_seconds") == 0
