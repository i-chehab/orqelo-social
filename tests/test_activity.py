from datetime import timedelta
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.posts.models import Post, PostActivity, PostMedia, PostTarget
from apps.publishing import tasks
from apps.publishing.adapters import PermanentError, PublishResult

pytestmark = pytest.mark.django_db
S = PostTarget.Status
A = PostActivity.Action
LATER = lambda h=2: (timezone.now() + timedelta(hours=h)).isoformat()  # noqa: E731


def actions(post_id):
    return list(PostActivity.objects.filter(post_id=post_id).order_by("at", "id")
                .values_list("action", flat=True))


def create(api, ig_account, image, **extra):
    body = {"caption": "hi", "account_ids": [ig_account.id], "media_ids": [image.id], **extra}
    r = api().post("/api/v1/posts/", body, format="json")
    assert r.status_code == 201, r.json()
    return r.json()["id"]


def test_create_records_actor_and_schedule(api, ig_account, image):
    pid = create(api, ig_account, image, scheduled_at=LATER())
    a = PostActivity.objects.get(post_id=pid)
    assert a.action == A.CREATED and a.actor == "u1" and "scheduled_at" in a.detail


def test_draft_create_has_no_schedule(api, ig_account, image):
    pid = create(api, ig_account, image)
    assert PostActivity.objects.get(post_id=pid).detail == {}


def test_edit_lists_what_changed(api, ig_account, li_account, image):
    pid = create(api, ig_account, image, scheduled_at=LATER())
    r = api().patch(f"/api/v1/posts/{pid}/", {
        "caption": "new", "account_ids": [ig_account.id, li_account.id],
        "scheduled_at": LATER(5),
    }, format="json")
    assert r.status_code == 200, r.json()
    edit = PostActivity.objects.get(post_id=pid, action=A.EDITED)
    assert edit.detail["changes"] == ["caption"]
    assert edit.detail["added"] == ["Ibrahim"]
    assert edit.detail["schedule"] == "rescheduled"


def test_schedule_a_draft(api, ig_account, image):
    pid = create(api, ig_account, image)
    api().patch(f"/api/v1/posts/{pid}/", {"scheduled_at": LATER()}, format="json")
    assert PostActivity.objects.get(post_id=pid, action=A.EDITED).detail["schedule"] == "scheduled"


def test_move_to_draft(api, ig_account, image):
    pid = create(api, ig_account, image, scheduled_at=LATER())
    api().patch(f"/api/v1/posts/{pid}/", {"scheduled_at": None}, format="json")
    edit = PostActivity.objects.get(post_id=pid, action=A.EDITED)
    assert edit.detail == {"schedule": "draft"}


def test_no_op_edit_records_nothing(api, ig_account, image):
    pid = create(api, ig_account, image)
    api().patch(f"/api/v1/posts/{pid}/", {"caption": "hi"}, format="json")
    assert actions(pid) == [A.CREATED]


def test_failed_edit_records_nothing(api, ig_account, stub_account, image):
    pid = create(api, ig_account, image)
    r = api().patch(f"/api/v1/posts/{pid}/", {
        "account_ids": [ig_account.id, stub_account.id], "scheduled_at": LATER(),
    }, format="json")
    assert r.status_code == 400
    assert actions(pid) == [A.CREATED]


def test_cancel_and_publish_now(api, ig_account, image):
    pid = create(api, ig_account, image, scheduled_at=LATER())
    api().post(f"/api/v1/posts/{pid}/cancel/")
    api().post(f"/api/v1/posts/{pid}/cancel/")  # nothing left to cancel: not logged twice
    api().post(f"/api/v1/posts/{pid}/publish-now/")
    assert actions(pid) == [A.CREATED, A.CANCELLED, A.PUBLISH_NOW]
    assert PostActivity.objects.get(post_id=pid, action=A.CANCELLED).detail == {"count": 1}


def test_activity_endpoint_newest_first_and_tenant_scoped(api, ig_account, image):
    pid = create(api, ig_account, image, scheduled_at=LATER())
    api().post(f"/api/v1/posts/{pid}/cancel/")
    body = api().get(f"/api/v1/posts/{pid}/activity/").json()
    assert [a["action"] for a in body] == ["cancelled", "created"]
    assert body[0]["actor"] == "u1"
    assert api("other-tenant").get(f"/api/v1/posts/{pid}/activity/").status_code == 404


@pytest.fixture
def target(tenant, ig_account, image):
    post = Post.objects.create(tenant=tenant, created_by="u1", format="feed", caption="c")
    PostMedia.objects.create(post=post, asset=image, position=0)
    return PostTarget.objects.create(
        post=post, account=ig_account, status=S.QUEUED, publish_at=timezone.now()
    )


def run_with(result=None, exc=None):
    adapter = mock.Mock()
    if exc:
        adapter.publish.side_effect = exc
    else:
        adapter.publish.return_value = result
    return mock.patch.object(tasks, "get_adapter", return_value=adapter)


def test_publish_records_system_event_with_account(target):
    with run_with(PublishResult(status="published", external_post_id="M1", external_url="https://x/p")):
        tasks.publish_target(target.id)
    a = PostActivity.objects.get(post=target.post)
    assert (a.action, a.actor, a.account_name, a.platform) == (A.PUBLISHED, "", "acme", "instagram")
    assert a.detail == {"url": "https://x/p"}


def test_inbox_and_failure_recorded(target):
    with run_with(PublishResult(status="inbox", external_post_id="P1")):
        tasks.publish_target(target.id)
    PostTarget.objects.filter(id=target.id).update(status=S.QUEUED)
    with run_with(exc=PermanentError("Caption too long")):
        tasks.publish_target(target.id)
    assert actions(target.post_id) == [A.IN_INBOX, A.FAILED]
    assert PostActivity.objects.get(action=A.FAILED).detail["error"] == "Caption too long"


def test_stuck_target_recorded_as_failed(target):
    PostTarget.objects.filter(id=target.id).update(
        status=S.PUBLISHING, updated_at=timezone.now() - timedelta(hours=1)
    )
    with mock.patch.object(tasks.publish_target, "delay"):
        tasks.dispatch_due_targets()
    a = PostActivity.objects.get(post=target.post)
    assert a.action == A.FAILED and "Check the platform" in a.detail["error"]


def test_recording_error_does_not_break_publishing(target):
    with mock.patch.object(PostActivity.objects, "create", side_effect=RuntimeError("db")), \
         run_with(PublishResult(status="published", external_post_id="M1")):
        assert tasks.publish_target(target.id) == "published"
    target.refresh_from_db()
    assert target.status == S.PUBLISHED


def test_bulk_import_marks_source(api, ig_account, image):
    when = (timezone.now() + timedelta(days=2)).strftime("%Y-%m-%d 18:30")
    csv = f"scheduled_at,accounts,caption,format,media\n{when},acme,hey,feed,{image.id}\n"
    f = SimpleUploadedFile("p.csv", csv.encode(), content_type="text/csv")
    r = api().post("/api/v1/import/", {"file": f, "timezone": "UTC", "commit": "true"},
                   format="multipart")
    assert r.status_code == 200 and r.json()["valid"] == 1, r.json()
    assert PostActivity.objects.get().detail["source"] == "csv"


def test_csv_preview_leaves_no_activity(api, ig_account, image):
    when = (timezone.now() + timedelta(days=2)).strftime("%Y-%m-%d 18:30")
    csv = f"scheduled_at,accounts,caption,format,media\n{when},acme,hey,feed,{image.id}\n"
    f = SimpleUploadedFile("p.csv", csv.encode(), content_type="text/csv")
    api().post("/api/v1/import/", {"file": f, "timezone": "UTC"}, format="multipart")
    assert not PostActivity.objects.exists()


def test_actor_name_from_token(ig_account, image):
    from rest_framework.test import APIClient
    from .conftest import make_token
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {make_token(user_name='Ibrahim Chehab')}")
    r = c.post("/api/v1/posts/", {"caption": "x", "account_ids": [ig_account.id],
                                  "media_ids": [image.id]}, format="json")
    a = PostActivity.objects.get(post_id=r.json()["id"])
    assert (a.actor, a.actor_name) == ("u1", "Ibrahim Chehab")
    body = c.get(f"/api/v1/posts/{a.post_id}/activity/").json()
    assert body[0]["actor_name"] == "Ibrahim Chehab"


# ------------------------------------------------------------------ retry
def partial(tenant, ig_account, li_account, image):
    post = Post.objects.create(tenant=tenant, created_by="u1", format="feed", caption="c")
    PostMedia.objects.create(post=post, asset=image, position=0)
    ok = PostTarget.objects.create(post=post, account=ig_account, status=S.PUBLISHED,
                                   published_at=timezone.now(), external_post_id="M1")
    bad = PostTarget.objects.create(post=post, account=li_account, status=S.FAILED,
                                    attempts=3, last_error="boom", state={"x": 1})
    return post, ok, bad


def test_retry_only_failed_targets(api, tenant, ig_account, li_account, image,
                                   django_capture_on_commit_callbacks):
    post, ok, bad = partial(tenant, ig_account, li_account, image)
    # publish-now refuses because one account already published
    assert api().post(f"/api/v1/posts/{post.id}/publish-now/").status_code == 409
    with mock.patch("apps.publishing.tasks.publish_target.delay") as delay, \
         django_capture_on_commit_callbacks(execute=True):
        r = api().post(f"/api/v1/posts/{post.id}/retry/", {}, format="json")
    assert r.status_code == 200, r.json()
    delay.assert_called_once_with(bad.id)
    ok.refresh_from_db(); bad.refresh_from_db()
    assert ok.status == S.PUBLISHED and ok.external_post_id == "M1"
    assert (bad.status, bad.attempts, bad.last_error, bad.state) == (S.QUEUED, 0, "", {})
    a = PostActivity.objects.get(post=post, action=A.RETRIED)
    assert a.detail == {"accounts": ["Ibrahim"]} and a.actor == "u1"


def test_retry_nothing_failed_is_409(api, tenant, ig_account, image):
    post = Post.objects.create(tenant=tenant, created_by="u1", caption="c")
    PostTarget.objects.create(post=post, account=ig_account, status=S.PUBLISHED)
    r = api().post(f"/api/v1/posts/{post.id}/retry/", {}, format="json")
    assert r.status_code == 409 and r.json()["code"] == "nothing_to_retry"


def test_retry_selected_and_validates(api, tenant, ig_account, li_account, image):
    post, ok, bad = partial(tenant, ig_account, li_account, image)
    r = api().post(f"/api/v1/posts/{post.id}/retry/", {"target_ids": [ok.id]}, format="json")
    assert r.status_code == 409  # ok isn't failed
    r = api().post(f"/api/v1/posts/{post.id}/retry/", {"target_ids": "x"}, format="json")
    assert r.status_code == 400
    PostMedia.objects.filter(post=post).delete()  # LinkedIn with format feed and no media is fine; IG would fail
    with mock.patch("apps.publishing.tasks.publish_target.delay"):
        r = api().post(f"/api/v1/posts/{post.id}/retry/", {"target_ids": [bad.id]}, format="json")
    assert r.status_code == 200


def test_retry_other_tenant_404(api, tenant, ig_account, li_account, image):
    post, ok, bad = partial(tenant, ig_account, li_account, image)
    assert api("t2").post(f"/api/v1/posts/{post.id}/retry/", {}, format="json").status_code == 404


def test_alt_text_saved_returned_and_logged(api, ig_account, image):
    pid = create(api, ig_account, image, media_alt={str(image.id): " A latte with a leaf "})
    body = api().get(f"/api/v1/posts/{pid}/").json()
    assert body["media_alt"] == {str(image.id): "A latte with a leaf"}
    api().patch(f"/api/v1/posts/{pid}/", {"media_alt": {str(image.id): "Latte art"}}, format="json")
    assert api().get(f"/api/v1/posts/{pid}/").json()["media_alt"] == {str(image.id): "Latte art"}
    assert PostActivity.objects.get(post_id=pid, action=A.EDITED).detail["changes"] == ["alt_text"]
