from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Platform, SocialAccount
from apps.events.models import WebhookEvent
from apps.tenants import limits
from apps.tenants.models import LimitAlert

from .conftest import make_token

pytestmark = pytest.mark.django_db


@pytest.fixture
def hooks_on(settings):
    settings.ORQELO_WEBHOOK_URL = "https://orqelo.example.com/hooks/social"
    settings.ORQELO_WEBHOOK_SECRET = "s"


def client(lim):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {make_token(limits=lim)}")
    return c


def soon():
    return (timezone.now() + timedelta(hours=1)).isoformat()


def accounts(tenant, n):
    return [SocialAccount.objects.create(tenant=tenant, platform=Platform.LINKEDIN, external_id=f"x{i}",
                                         display_name=f"A{i}", access_token="t") for i in range(n)]


def test_level():
    assert limits.level(7, 10) == "" and limits.level(8, 10) == "near"
    assert limits.level(10, 10) == "full" and limits.level(12, 10) == "full"
    assert limits.level(99, None) == ""


def test_attention_lists_limits_at_80_percent(tenant):
    accs = accounts(tenant, 4)
    c = client({"accounts": 5, "posts_per_month": 10})
    c.post("/api/v1/posts/", {"caption": "x", "account_ids": [a.id for a in accs], "scheduled_at": soon()},
           format="json")
    w = c.get("/api/v1/attention/").json()["limits"]
    assert w == [{"key": "accounts", "used": 4, "limit": 5, "level": "near", "period": ""}]
    assert client({}).get("/api/v1/attention/").json()["limits"] == []


def test_webhook_once_per_level_and_month(tenant, hooks_on, django_capture_on_commit_callbacks):
    accs = accounts(tenant, 5)
    c = client({"posts_per_month": 10})
    body = {"caption": "x", "account_ids": [a.id for a in accs[:4]], "scheduled_at": soon()}
    with mock.patch("apps.events.webhooks.deliver_webhook.delay"):
        with django_capture_on_commit_callbacks(execute=True):
            c.post("/api/v1/posts/", body, format="json")      # 4/10
        with django_capture_on_commit_callbacks(execute=True):
            c.post("/api/v1/posts/", body, format="json")      # 8/10 -> near
        with django_capture_on_commit_callbacks(execute=True):
            c.post("/api/v1/posts/", {**body, "account_ids": [accs[4].id]}, format="json")  # 9/10: no repeat
        with django_capture_on_commit_callbacks(execute=True):
            c.post("/api/v1/posts/", {**body, "account_ids": [accs[4].id]}, format="json")  # 10/10 -> reached
    ev = list(WebhookEvent.objects.order_by("created_at").values_list("type", "data"))
    period = timezone.now().strftime("%Y-%m")
    assert ev == [
        ("plan.limit_near", {"key": "posts_per_month", "used": 8, "limit": 10, "period": period}),
        ("plan.limit_reached", {"key": "posts_per_month", "used": 10, "limit": 10, "period": period}),
    ]


def test_jump_past_full_sends_only_reached(tenant, hooks_on):
    tenant.limits = {"accounts": 2}
    tenant.save()
    accounts(tenant, 3)
    with mock.patch("apps.events.webhooks.deliver_webhook.delay"):
        limits.notify(tenant)
        limits.notify(tenant)
    assert list(WebhookEvent.objects.values_list("type", flat=True)) == ["plan.limit_reached"]


def test_accounts_rearm_after_dropping_back(tenant, hooks_on):
    tenant.limits = {"accounts": 5}
    tenant.save()
    accs = accounts(tenant, 4)
    with mock.patch("apps.events.webhooks.deliver_webhook.delay"):
        limits.notify(tenant)
        accs[0].delete()
        limits.notify(tenant)
        assert not LimitAlert.objects.exists()
        accounts(tenant, 1)  # x0 again, back at 4/5
        limits.notify(tenant)
    assert WebhookEvent.objects.filter(type="plan.limit_near").count() == 2


def test_no_limits_no_work(tenant, django_assert_num_queries):
    with django_assert_num_queries(0):
        assert limits.warnings(tenant) == []
