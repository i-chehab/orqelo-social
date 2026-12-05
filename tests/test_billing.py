from datetime import timedelta
from io import StringIO
from unittest import mock

import pytest
from django.core import mail
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing.logic import set_plan, sweep
from apps.billing.models import Plan, UpgradeRequest
from apps.identity import messaging
from apps.posts.models import Post, PostTarget
from apps.publishing import tasks
from apps.tenants.models import Tenant

pytestmark = pytest.mark.django_db
PW = "correct horse battery 9"


@pytest.fixture(autouse=True)
def no_mail_tasks():
    with mock.patch.object(messaging.deliver_email, "delay"):
        yield


def c(access=None):
    cl = APIClient()
    cl.defaults["HTTP_X_REQUESTED_WITH"] = "fetch"
    if access:
        cl.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    return cl


def signup(email="sara@acme.com"):
    r = c().post("/api/v1/auth/signup/", {"email": email, "password": PW, "name": "Sara", "workspace": "Acme"},
                 format="json")
    assert r.status_code == 201, r.json()
    return r.json()["access"], Tenant.objects.get(external_id=r.json()["me"]["workspace"])


def test_trial_uses_pro_limits_and_billing_page():
    access, t = signup()
    assert t.plan.code == "pro" and t.plan_status == "trial" and t.limits["accounts"] == 10
    b = c(access).get("/api/v1/billing/").json()
    assert b["status"] == "trial" and b["plan"]["code"] == "pro"
    assert [p["code"] for p in b["plans"]] == ["starter", "pro", "business"]
    assert b["usage"]["seats"] == {"used": 1, "limit": 5} and b["usage"]["accounts"]["limit"] == 10


def test_ended_trial_is_read_only_and_stops_publishing(settings, ig_account):
    access, t = signup()
    api = c(access)
    t.trial_ends_at = timezone.now() - timedelta(minutes=1)
    t.save()
    assert api.get("/api/v1/posts/").status_code == 200
    r = api.post("/api/v1/snippets/", {"kind": "hashtags", "name": "x", "text": "#a"}, format="json")
    assert r.status_code == 402 and r.json()["detail"].startswith("Your trial")
    assert c(access).get("/api/v1/billing/").json()["status"] == "expired"
    # Plan requests and team still work.
    settings.STUDIO_SALES_EMAIL = "sales@example.com"
    from django.test.utils import CaptureQueriesContext  # noqa: F401
    assert api.post("/api/v1/billing/request/", {"plan": "starter", "note": "pay by OMT"}, format="json").status_code == 200
    assert UpgradeRequest.objects.get().plan.code == "starter"
    # Scheduled posts of a blocked workspace don't go out.
    ig_account.tenant = t
    ig_account.save()
    post = Post.objects.create(tenant=t, created_by="1", caption="x")
    target = PostTarget.objects.create(post=post, account=ig_account, status="scheduled",
                                       publish_at=timezone.now() - timedelta(minutes=1))
    with mock.patch("apps.publishing.tasks.publish_target.delay") as pub:
        tasks.dispatch_due_targets()
    pub.assert_not_called()
    target.refresh_from_db()
    assert target.status == "scheduled"
    # Activating a plan opens it again, with that plan's limits.
    set_plan(t, Plan.objects.get(code="starter"), months=1)
    t.refresh_from_db()
    assert t.plan_status == "active" and t.limits["accounts"] == 3 and t.paid_until > timezone.now() + timedelta(days=29)
    assert api.post("/api/v1/snippets/", {"kind": "hashtags", "name": "x", "text": "#a"}, format="json").status_code == 201


def test_sweep_and_command():
    _, t = signup()
    now = timezone.now()
    t.trial_ends_at = now - timedelta(hours=1)
    t.save()
    assert sweep(now)["trial_ended"] == 1
    t.refresh_from_db()
    assert t.plan_status == "expired"
    out = StringIO()
    call_command("set_plan", t.external_id, "business", "--months", "2", stdout=out)
    t.refresh_from_db()
    assert t.plan.code == "business" and "paid until" in out.getvalue()
    # Renewal extends from the current paid-until.
    before = t.paid_until
    call_command("set_plan", t.external_id, "business", stdout=StringIO())
    t.refresh_from_db()
    assert t.paid_until == before + timedelta(days=30)
    t.paid_until = now - timedelta(days=1)
    t.save()
    assert sweep(now)["past_due"] == 1
    t.refresh_from_db()
    assert t.plan_status == "past_due" and not t.access_blocked  # grace
    assert sweep(now + timedelta(days=3))["expired"] == 1


def test_editor_cant_request_plan_and_orqelo_has_no_billing(api, tenant):
    access, t = signup()
    from apps.identity.models import Membership, User
    u = User.objects.create(email="e@acme.com")
    u.set_password(PW)
    u.save()
    Membership.objects.create(user=u, tenant=t, role="editor")
    e = c(c().post("/api/v1/auth/login/", {"email": "e@acme.com", "password": PW}, format="json").json()["access"])
    assert e.post("/api/v1/billing/request/", {"plan": "pro"}, format="json").status_code == 403
    assert api().get("/api/v1/billing/").status_code == 403
