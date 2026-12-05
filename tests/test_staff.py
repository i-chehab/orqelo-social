from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

import pytest
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.billing.models import Plan, UpgradeRequest
from apps.identity import messaging
from apps.identity.models import RefreshToken, User
from apps.posts.models import Post, PostTarget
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


def signup(email, workspace="Acme"):
    r = c().post("/api/v1/auth/signup/", {"email": email, "password": PW, "name": email.split("@")[0],
                                          "workspace": workspace}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()["access"], Tenant.objects.get(external_id=r.json()["me"]["workspace"])


@pytest.fixture
def boss():
    access, _ = signup("boss@studio.test", "HQ")
    call_command("make_staff", "boss@studio.test", stdout=StringIO())
    return c(access)


@pytest.fixture
def customer():
    access, t = signup("sara@acme.com")
    return access, t


def test_only_staff(customer, api):
    access, _ = customer
    for client in (c(access), api(), c()):
        assert client.get("/api/v1/staff/overview/").status_code in (401, 403)
    me = c(access).get("/api/v1/auth/me/").json()
    assert me["is_staff"] is False


def test_make_staff_command(customer):
    access, _ = customer
    with pytest.raises(Exception):
        call_command("make_staff", "nobody@x.com", stdout=StringIO())
    call_command("make_staff", "SARA@acme.com", stdout=StringIO())
    assert c(access).get("/api/v1/staff/overview/").status_code == 200  # same token: checked per request
    assert c(access).get("/api/v1/auth/me/").json()["is_staff"] is True
    call_command("make_staff", "sara@acme.com", "--remove", stdout=StringIO())
    assert c(access).get("/api/v1/staff/overview/").status_code == 403


def test_overview(boss, customer):
    _, t = customer
    pro = Plan.objects.get(code="pro")
    old = Tenant.objects.create(external_id="ws_paid", source="studio", name="Paid", plan=pro, plan_status="active",
                                paid_until=timezone.now() + timedelta(days=3))
    Tenant.objects.create(external_id="ws_late", source="studio", name="Late", plan_status="trial",
                          trial_ends_at=timezone.now() - timedelta(hours=1))
    Tenant.objects.create(external_id="77", source="orqelo")
    UpgradeRequest.objects.create(tenant=t, plan=pro, requested_by="1")
    o = boss.get("/api/v1/staff/overview/").json()
    w = o["workspaces"]
    # HQ + Acme on trial; the ended trial counts as free (it moves there on its next request or sweep).
    assert (w["trial"], w["active"], w["free"], w["expired"], w["orqelo"]) == (2, 1, 1, 0, 1)
    assert o["monthly_revenue"] == {"USD": float(pro.price_monthly)}
    assert o["open_requests"] == 1 and o["users"] == 2
    assert [x["id"] for x in o["renewals_due"]] == [old.external_id]
    assert {x["name"] for x in o["trials_ending"]} == set()  # 14-day trials aren't ending this week


def test_workspaces_list_and_detail(boss, customer):
    _, t = customer
    r = boss.get("/api/v1/staff/workspaces/?q=sara@").json()
    assert r["count"] == 1 and r["results"][0]["owner"] == "sara@acme.com"
    assert r["results"][0]["members"] == 1 and r["results"][0]["plan"] == "pro"
    assert boss.get("/api/v1/staff/workspaces/?status=active").json()["count"] == 0
    d = boss.get(f"/api/v1/staff/workspaces/{t.external_id}/").json()
    assert d["members"][0]["role"] == "owner" and d["usage"]["seats"]["used"] == 1
    assert boss.get("/api/v1/staff/workspaces/ws_nope/").status_code == 404


def test_set_plan_settles_request_and_logs(boss, customer):
    access, t = customer
    starter = Plan.objects.get(code="starter")
    UpgradeRequest.objects.create(tenant=t, plan=starter, requested_by="1")
    r = boss.post(f"/api/v1/staff/workspaces/{t.external_id}/plan/", {"plan": "starter", "months": 3}, format="json")
    assert r.status_code == 200, r.json()
    t.refresh_from_db()
    assert t.plan == starter and t.plan_status == "active" and t.limits == starter.limits
    assert (t.paid_until - timezone.now()).days >= 89
    assert not UpgradeRequest.objects.filter(handled_at__isnull=True).exists()
    ev = AuditEvent.objects.get(tenant=t, action="plan_changed")
    assert ev.actor_name == "Social Studio team" and ev.detail["plan"] == "starter"
    # The customer sees it in their activity log.
    feed = c(access).get("/api/v1/activity/").json()
    assert any(e.get("action") == "plan_changed" for e in feed["results"])

    assert boss.post(f"/api/v1/staff/workspaces/{t.external_id}/plan/", {"plan": "starter", "months": 0},
                     format="json").status_code == 400
    assert boss.post(f"/api/v1/staff/workspaces/{t.external_id}/plan/",
                     {"plan": "starter", "until": "2020-01-01T00:00:00Z"}, format="json").status_code == 400
    orq = Tenant.objects.create(external_id="88", source="orqelo")
    assert boss.post(f"/api/v1/staff/workspaces/{orq.external_id}/plan/", {"plan": "starter"},
                     format="json").status_code == 400


def test_extend_trial_and_cancel(boss, customer):
    _, t = customer
    Tenant.objects.filter(id=t.id).update(plan_status="expired", trial_ends_at=timezone.now() - timedelta(days=2))
    r = boss.post(f"/api/v1/staff/workspaces/{t.external_id}/extend-trial/", {"days": 7}, format="json")
    assert r.status_code == 200 and r.json()["workspace"]["status"] == "trial"
    t.refresh_from_db()
    assert not t.access_blocked and 6 <= (t.trial_ends_at - timezone.now()).days <= 7
    assert boss.post(f"/api/v1/staff/workspaces/{t.external_id}/extend-trial/", {"days": 500},
                     format="json").status_code == 400
    assert boss.post(f"/api/v1/staff/workspaces/{t.external_id}/cancel/").json()["workspace"]["blocked"] is True


def test_suspend_and_resume(boss, customer, ig_account):
    access, t = customer
    ig_account.tenant = t
    ig_account.save()
    post = Post.objects.create(tenant=t, caption="x")
    target = PostTarget.objects.create(post=post, account=ig_account, status="scheduled",
                                       publish_at=timezone.now() + timedelta(minutes=1))
    assert boss.post(f"/api/v1/staff/workspaces/{t.external_id}/suspend/").status_code == 200
    assert c(access).get("/api/v1/posts/").status_code == 401
    PostTarget.objects.filter(id=target.id).update(publish_at=timezone.now() - timedelta(minutes=5))
    r = boss.post(f"/api/v1/staff/workspaces/{t.external_id}/resume/").json()
    assert r["missed"] == 1 and r["workspace"]["active"] is True
    target.refresh_from_db()
    assert target.status == "failed"
    assert c(access).get("/api/v1/posts/").status_code == 200
    # Never their own workspace.
    own = User.objects.get(email="boss@studio.test").memberships.get().tenant
    assert boss.post(f"/api/v1/staff/workspaces/{own.external_id}/suspend/").status_code == 400


def test_requests_and_dismiss(boss, customer):
    _, t = customer
    r1 = UpgradeRequest.objects.create(tenant=t, plan=Plan.objects.get(code="business"), requested_by="1",
                                       requested_by_name="Sara", contact="sara@acme.com", note="call me")
    rows = boss.get("/api/v1/staff/requests/").json()["results"]
    assert rows[0]["workspace_name"] == "Acme" and rows[0]["plan"] == "business" and rows[0]["note"] == "call me"
    assert boss.post(f"/api/v1/staff/requests/{r1.id}/dismiss/").json()["request"]["handled_at"]
    assert boss.get("/api/v1/staff/requests/").json()["results"] == []
    assert len(boss.get("/api/v1/staff/requests/?all=true").json()["results"]) == 1


def test_users_block_and_unblock(boss, customer):
    access, _ = customer
    rows = boss.get("/api/v1/staff/users/?q=acme").json()["results"]
    assert len(rows) == 1 and rows[0]["workspaces"][0]["role"] == "owner"
    uid = rows[0]["id"]
    assert boss.post(f"/api/v1/staff/users/{uid}/active/", {"active": False}, format="json").status_code == 200
    assert c(access).get("/api/v1/posts/").status_code == 401
    assert not RefreshToken.objects.filter(user_id=uid, revoked_at__isnull=True).exists()
    r = c().post("/api/v1/auth/login/", {"email": "sara@acme.com", "password": PW}, format="json")
    assert r.status_code in (400, 401, 403)
    assert boss.post(f"/api/v1/staff/users/{uid}/active/", {"active": True}, format="json").json()["user"]["active"]
    assert c().post("/api/v1/auth/login/", {"email": "sara@acme.com", "password": PW},
                    format="json").status_code == 200
    me = User.objects.get(email="boss@studio.test")
    assert boss.post(f"/api/v1/staff/users/{me.id}/active/", {"active": False}, format="json").status_code == 400


def test_plans_edit_updates_workspaces(boss, customer):
    _, t = customer
    rows = boss.get("/api/v1/staff/plans/").json()["results"]
    pro = next(p for p in rows if p["code"] == "pro")
    assert pro["workspaces"] == 2  # HQ and Acme on the trial
    r = boss.patch(f"/api/v1/staff/plans/{pro['id']}/", {"price_monthly": "59.00", "limits": {"accounts": 12},
                                                         "code": "renamed"}, format="json")
    assert r.status_code == 200, r.json()
    p = Plan.objects.get(id=pro["id"])
    assert p.code == "pro" and p.price_monthly == Decimal("59.00")
    t.refresh_from_db()
    assert t.limits == {"accounts": 12}
    assert boss.patch(f"/api/v1/staff/plans/{pro['id']}/", {"limits": {"posts": -1}},
                      format="json").status_code == 400
    r = boss.post("/api/v1/staff/plans/", {"code": "agency", "name": "Agency", "price_monthly": "199",
                                           "limits": {"seats": 20}, "is_public": False}, format="json")
    assert r.status_code == 201 and r.json()["plan"]["is_public"] is False
    assert boss.post("/api/v1/staff/plans/", {"code": "agency", "name": "Again"}, format="json").status_code == 400


def test_free_workspaces_filter_and_trial_back(boss, customer):
    access, t = customer
    t.trial_ends_at = timezone.now() - timedelta(minutes=1)
    t.save()
    c(access).get("/api/v1/billing/")  # moves to free
    rows = boss.get("/api/v1/staff/workspaces/?status=free").json()["results"]
    assert [r["id"] for r in rows] == [t.external_id] and rows[0]["plan"] == "free"
    r = boss.post(f"/api/v1/staff/workspaces/{t.external_id}/extend-trial/", {"days": 5}, format="json")
    assert r.status_code == 200 and r.json()["workspace"]["status"] == "trial" and r.json()["workspace"]["plan"] == "pro"
    t.refresh_from_db()
    assert t.limits["accounts"] == 10
    r = boss.post(f"/api/v1/staff/workspaces/{t.external_id}/plan/", {"plan": "free"}, format="json")
    assert r.json()["workspace"]["status"] == "free" and r.json()["workspace"]["paid_until"] is None
