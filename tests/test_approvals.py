"""Approval before publishing (apps/posts/approval.py)."""
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.events.models import WebhookEvent
from apps.posts.models import Post, PostActivity, PostTarget
from tests.conftest import make_token

pytestmark = pytest.mark.django_db
S = PostTarget.Status
READ_WRITE = ["social_studio:read", "social_studio:write"]
APPROVER = READ_WRITE + ["social_studio:approve"]


def client(perms=None, user="u1", name="Sara"):
    extra = {"user_name": name}
    if perms is not None:
        extra["perms"] = perms
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {make_token('t1', user, **extra)}")
    return c


@pytest.fixture
def hooks(settings):
    settings.ORQELO_WEBHOOK_URL, settings.ORQELO_WEBHOOK_SECRET = "https://orq.test/hook", "s" * 32
    with mock.patch("apps.events.webhooks.deliver_webhook.delay"):
        yield


@pytest.fixture
def required(tenant):
    tenant.require_approval = True
    tenant.save()
    return tenant


def later(hours=5):
    return (timezone.now() + timedelta(hours=hours)).isoformat()


def schedule(c, account, when=None, caption="Hello"):
    return c.post("/api/v1/posts/", {"caption": caption, "account_ids": [account.id],
                                     "scheduled_at": when or later()}, format="json")


def statuses(post_id):
    return list(PostTarget.objects.filter(post_id=post_id).values_list("status", flat=True))


def test_off_by_default_nothing_changes(tenant, li_account):
    r = schedule(client(READ_WRITE), li_account)
    assert r.status_code == 201 and r.json()["approval"] == ""
    assert statuses(r.json()["id"]) == [S.SCHEDULED]


def test_config_reports_support_and_who_can_toggle(tenant):
    assert client().get("/api/v1/config/").json()["approvals_supported"] is False
    r = client().patch("/api/v1/config/", {"require_approval": True}, format="json")
    assert r.status_code == 409  # Orqelo doesn't send perms yet: can't enforce
    r = client(READ_WRITE).patch("/api/v1/config/", {"require_approval": True}, format="json")
    assert r.status_code == 403
    r = client(APPROVER).patch("/api/v1/config/", {"require_approval": True}, format="json")
    assert r.status_code == 200 and r.json()["require_approval"] is True
    body = client(READ_WRITE).get("/api/v1/config/").json()
    assert (body["approvals_supported"], body["can_approve"], body["require_approval"]) == (True, False, True)


def test_member_post_waits_then_approver_approves(required, li_account, hooks):
    r = schedule(client(READ_WRITE, name="Member Mo"), li_account)
    assert r.status_code == 201, r.json()
    pid = r.json()["id"]
    assert r.json()["approval"] == "pending" and r.json()["created_by_name"] == "Member Mo"
    assert statuses(pid) == [S.DRAFT]  # the dispatcher never sees it
    ev = WebhookEvent.objects.get(type="post.approval_requested")
    assert ev.data["post_id"] == pid and ev.data["author_name"] == "Member Mo"
    assert ev.data["platforms"] == ["linkedin"]

    # the member can't approve or publish it now
    assert client(READ_WRITE).post(f"/api/v1/posts/{pid}/approve/").status_code == 403
    r = client(READ_WRITE).post(f"/api/v1/posts/{pid}/publish-now/")
    assert r.status_code == 403 and r.json()["code"] == "approval_required"

    # approvers see it in attention and can filter for it
    att = client(APPROVER, user="boss").get("/api/v1/attention/").json()
    assert att["approvals"] == 1 and att["total"] >= 1
    assert client(READ_WRITE).get("/api/v1/attention/").json()["approvals"] == 0
    listed = client(APPROVER, user="boss").get("/api/v1/posts/?approval=pending").json()["results"]
    assert [p["id"] for p in listed] == [pid]

    r = client(APPROVER, user="boss", name="Boss").post(f"/api/v1/posts/{pid}/approve/",
                                                       {"note": "Nice"}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["approval"] == "approved" and r.json()["approval_by_name"] == "Boss"
    assert statuses(pid) == [S.SCHEDULED]
    assert WebhookEvent.objects.filter(type="post.approved").count() == 1
    acts = list(PostActivity.objects.filter(post_id=pid).values_list("action", flat=True))
    assert "submitted" in acts and "approved" in acts
    # approving twice is a conflict
    assert client(APPROVER, user="boss").post(f"/api/v1/posts/{pid}/approve/").status_code == 409


def test_reject_needs_note_and_resubmit_on_edit(required, li_account, hooks):
    pid = schedule(client(READ_WRITE), li_account).json()["id"]
    boss = client(APPROVER, user="boss", name="Boss")
    assert boss.post(f"/api/v1/posts/{pid}/reject/", {"note": " "}, format="json").status_code == 400
    r = boss.post(f"/api/v1/posts/{pid}/reject/", {"note": "Fix the price"}, format="json")
    assert r.status_code == 200 and r.json()["approval"] == "rejected"
    assert r.json()["approval_note"] == "Fix the price" and statuses(pid) == [S.DRAFT]
    assert client(READ_WRITE).get("/api/v1/attention/").json()["rejected"] == 1

    r = client(READ_WRITE).patch(f"/api/v1/posts/{pid}/", {"caption": "Fixed price"}, format="json")
    assert r.status_code == 200 and r.json()["approval"] == "pending"
    assert WebhookEvent.objects.filter(type="post.approval_requested").count() == 2
    assert statuses(pid) == [S.DRAFT]


def test_member_edit_of_approved_post_goes_back_for_approval(required, li_account, hooks):
    pid = schedule(client(READ_WRITE), li_account).json()["id"]
    client(APPROVER, user="boss").post(f"/api/v1/posts/{pid}/approve/")
    assert statuses(pid) == [S.SCHEDULED]
    r = client(READ_WRITE).patch(f"/api/v1/posts/{pid}/", {"caption": "sneaky change"}, format="json")
    assert r.json()["approval"] == "pending" and statuses(pid) == [S.DRAFT]


def test_approver_posts_and_edits_never_wait(required, li_account, hooks):
    boss = client(APPROVER, user="boss")
    r = schedule(boss, li_account)
    assert r.json()["approval"] == "approved" and statuses(r.json()["id"]) == [S.SCHEDULED]
    # an approver fixing a typo in someone's pending post doesn't approve it by accident
    pid = schedule(client(READ_WRITE), li_account).json()["id"]
    r = boss.patch(f"/api/v1/posts/{pid}/", {"caption": "typo fixed"}, format="json")
    assert r.json()["approval"] == "pending" and statuses(pid) == [S.DRAFT]
    # but "publish now" by an approver is an approval
    r = boss.post(f"/api/v1/posts/{pid}/publish-now/")
    assert r.status_code == 200 and r.json()["approval"] == "approved"
    assert statuses(pid) == [S.SCHEDULED]
    assert WebhookEvent.objects.filter(type="post.approval_requested").count() == 1


def test_late_approval_goes_out_now(required, li_account, hooks):
    pid = schedule(client(READ_WRITE), li_account).json()["id"]
    Post.objects.filter(id=pid).update(scheduled_at=timezone.now() - timedelta(hours=2))
    r = client(APPROVER, user="boss").post(f"/api/v1/posts/{pid}/approve/")
    assert r.status_code == 200
    t = PostTarget.objects.get(post_id=pid)
    assert t.status == S.SCHEDULED and t.publish_at >= timezone.now() - timedelta(minutes=1)
    act = PostActivity.objects.get(post_id=pid, action="approved")
    assert act.detail.get("late") is True


def test_drafts_and_unknown_perms_unaffected(required, li_account):
    # an unscheduled draft never needs approval
    r = client(READ_WRITE).post("/api/v1/posts/", {"caption": "d", "account_ids": [li_account.id]}, format="json")
    assert r.json()["approval"] == ""
    # without the perms claim everyone counts as an approver (Orqelo not sending it yet)
    r = schedule(client(None), li_account)
    assert r.json()["approval"] == "approved" and statuses(r.json()["id"]) == [S.SCHEDULED]


def test_turning_off_leaves_waiting_posts_waiting(required, li_account, hooks):
    pid = schedule(client(READ_WRITE), li_account).json()["id"]
    client(APPROVER, user="boss").patch("/api/v1/config/", {"require_approval": False}, format="json")
    assert Post.objects.get(id=pid).approval == "pending" and statuses(pid) == [S.DRAFT]
    r = schedule(client(READ_WRITE), li_account)
    assert r.json()["approval"] == "" and statuses(r.json()["id"]) == [S.SCHEDULED]


def test_csv_import_by_member_waits(required, li_account, hooks):
    when = (timezone.now() + timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
    csv = f"caption,accounts,scheduled_at\nFrom CSV,{li_account.id},{when}\n"
    from django.core.files.uploadedfile import SimpleUploadedFile
    f = SimpleUploadedFile("p.csv", csv.encode(), content_type="text/csv")
    r = client(READ_WRITE).post("/api/v1/import/", {"file": f, "commit": "true", "timezone": "UTC"},
                                format="multipart")
    assert r.status_code in (200, 201), r.json()
    p = Post.objects.get(caption="From CSV")
    assert p.approval == "pending" and statuses(p.id) == [S.DRAFT]


def test_calendar_seasons_setting(tenant):
    r = client(APPROVER).patch("/api/v1/config/", {"calendar_seasons": ["lb", "islamic", "lb"]}, format="json")
    assert r.status_code == 200 and r.json()["calendar_seasons"] == ["islamic", "lb"]
    r = client(APPROVER).patch("/api/v1/config/", {"calendar_seasons": ["mars"]}, format="json")
    assert r.status_code == 400
    assert client(READ_WRITE).patch("/api/v1/config/", {"calendar_seasons": []}, format="json").status_code == 403
