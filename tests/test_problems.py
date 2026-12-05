from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from apps.posts.models import Post, PostTarget
from apps.publishing.adapters.base import AuthError, PermanentError, RetryableError
from apps.publishing.tasks import publish_target

pytestmark = pytest.mark.django_db
S = PostTarget.Status


def target(tenant, account, caption="x"):
    post = Post.objects.create(tenant=tenant, created_by="u", caption=caption, scheduled_at=timezone.now())
    return PostTarget.objects.create(post=post, account=account, status=S.QUEUED, publish_at=timezone.now())


@pytest.mark.parametrize("exc,kind", [
    (PermanentError("Caption too long"), "content"),
    (AuthError("token revoked"), "account"),
    (ValueError("oops"), "internal"),
])
def test_failure_records_kind(tenant, li_account, exc, kind):
    t = target(tenant, li_account)
    with mock.patch("apps.publishing.adapters.linkedin.LinkedInAdapter.publish", side_effect=exc):
        assert publish_target(t.id) == "failed"
    t.refresh_from_db()
    assert t.error_kind == kind


def test_gave_up_kind(tenant, li_account, settings):
    t = target(tenant, li_account)
    t.attempts = 99
    t.save()
    with mock.patch("apps.publishing.adapters.linkedin.LinkedInAdapter.publish", side_effect=RetryableError("503")):
        publish_target(t.id)
    t.refresh_from_db()
    assert t.status == S.FAILED and t.error_kind == "gave_up"


def test_problems_list(api, tenant, li_account, ig_account):
    a = target(tenant, li_account, "Old style")
    PostTarget.objects.filter(id=a.id).update(status=S.FAILED, last_error="Access token expired; reconnect the account.")
    b = target(tenant, ig_account, "Bad image")
    PostTarget.objects.filter(id=b.id).update(status=S.FAILED, last_error="Instagram only takes JPEG", error_kind="content")
    c = target(tenant, ig_account, "Long ago")
    PostTarget.objects.filter(id=c.id).update(status=S.FAILED, last_error="x", updated_at=timezone.now() - timedelta(days=40))
    target(tenant, li_account, "fine")  # not failed
    body = api().get("/api/v1/problems/").json()
    assert [i["caption_preview"] for i in body["items"]] == ["Bad image", "Old style"]
    assert {i["caption_preview"]: i["kind"] for i in body["items"]} == {"Bad image": "content", "Old style": "account"}
    assert body["counts"] == {"content": 1, "account": 1} and body["truncated"] is False
    assert len(api().get("/api/v1/problems/?days=60").json()["items"]) == 3
    assert api("t2").get("/api/v1/problems/").json()["items"] == []


def test_retry_clears_kind(api, tenant, li_account):
    t = target(tenant, li_account)
    PostTarget.objects.filter(id=t.id).update(status=S.FAILED, last_error="boom", error_kind="gave_up")
    with mock.patch("apps.publishing.tasks.publish_target.delay"):
        r = api().post(f"/api/v1/posts/{t.post_id}/retry/")
    assert r.status_code == 200
    t.refresh_from_db()
    assert t.status == S.QUEUED and t.error_kind == ""
