from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from apps.accounts.models import SocialAccount
from apps.posts.models import Post, PostMedia, PostTarget
from apps.publishing import tasks
from apps.publishing.adapters import AuthError, PermanentError, PublishResult, RetryableError

pytestmark = pytest.mark.django_db(transaction=True)
S = PostTarget.Status


@pytest.fixture
def target(tenant, ig_account, image):
    post = Post.objects.create(tenant=tenant, created_by="u1", format="feed", caption="c")
    PostMedia.objects.create(post=post, asset=image, position=0)
    return PostTarget.objects.create(
        post=post, account=ig_account, status=S.QUEUED, publish_at=timezone.now()
    )


@pytest.fixture
def no_enqueue():
    with mock.patch.object(tasks.publish_target, "apply_async") as a, \
         mock.patch.object(tasks.publish_target, "delay") as d:
        yield a, d


def run_with(result=None, exc=None):
    adapter = mock.Mock()
    if exc:
        adapter.publish.side_effect = exc
    else:
        adapter.publish.return_value = result
    return mock.patch.object(tasks, "get_adapter", return_value=adapter)


def test_dispatch_only_due(target, no_enqueue):
    PostTarget.objects.filter(id=target.id).update(
        status=S.SCHEDULED, publish_at=timezone.now() - timedelta(seconds=5)
    )
    future = PostTarget.objects.create(
        post=target.post, account=SocialAccount.objects.create(
            tenant=target.post.tenant, platform="instagram", external_id="other", access_token="t"
        ),
        status=S.SCHEDULED, publish_at=timezone.now() + timedelta(hours=1),
    )
    assert tasks.dispatch_due_targets() == 1
    _, delay = no_enqueue
    delay.assert_called_once_with(target.id)
    target.refresh_from_db(); future.refresh_from_db()
    assert target.status == S.QUEUED and future.status == S.SCHEDULED


def test_publish_success(target, no_enqueue):
    with run_with(PublishResult(status="published", external_post_id="M1", external_url="u")):
        assert tasks.publish_target(target.id) == "published"
    target.refresh_from_db()
    assert target.status == S.PUBLISHED and target.external_post_id == "M1"
    assert target.published_at and target.log.first().outcome == "published"


def test_processing_reschedules_poll(target, no_enqueue):
    with run_with(PublishResult(status="processing", state={"container_id": "C"}, retry_in=30)):
        assert tasks.publish_target(target.id) == "processing"
    target.refresh_from_db()
    assert target.status == S.PROCESSING and target.state == {"container_id": "C"}
    apply_async, _ = no_enqueue
    apply_async.assert_called_once_with((target.id,), countdown=30)


def test_retryable_backs_off(target, no_enqueue):
    with run_with(exc=RetryableError("429")):
        assert tasks.publish_target(target.id) == "retry"
    target.refresh_from_db()
    assert target.status == S.QUEUED and target.attempts == 1
    no_enqueue[0].assert_called_once_with((target.id,), countdown=30)


def test_gives_up_after_max_attempts(target, no_enqueue, settings):
    settings.PUBLISH_MAX_ATTEMPTS = 2
    PostTarget.objects.filter(id=target.id).update(attempts=1)
    with run_with(exc=RetryableError("still down")):
        assert tasks.publish_target(target.id) == "failed"
    target.refresh_from_db()
    assert target.status == S.FAILED and "Gave up" in target.last_error


def test_auth_error_flags_account(target, no_enqueue):
    with run_with(exc=AuthError("token expired")):
        tasks.publish_target(target.id)
    target.refresh_from_db()
    assert target.status == S.FAILED
    assert target.account.status == SocialAccount.Status.NEEDS_REAUTH


def test_permanent_error_fails(target, no_enqueue):
    with run_with(exc=PermanentError("bad media")):
        tasks.publish_target(target.id)
    target.refresh_from_db()
    assert target.status == S.FAILED and target.last_error == "bad media"


def test_adapter_crash_fails_without_loop(target, no_enqueue):
    with run_with(exc=KeyError("id")):
        assert tasks.publish_target(target.id) == "failed"
    no_enqueue[0].assert_not_called()


def test_already_claimed_is_skipped(target, no_enqueue):
    PostTarget.objects.filter(id=target.id).update(status=S.PUBLISHING)
    with run_with(PublishResult(status="published")) as get:
        assert tasks.publish_target(target.id) == "skipped"
    get.assert_not_called()


def test_reauth_account_not_published(target, no_enqueue):
    SocialAccount.objects.filter(id=target.account_id).update(
        status=SocialAccount.Status.NEEDS_REAUTH
    )
    with run_with(PublishResult(status="published")) as get:
        assert tasks.publish_target(target.id) == "failed"
    get.assert_not_called()


def test_stuck_publishing_marked_failed_not_retried(target, no_enqueue):
    PostTarget.objects.filter(id=target.id).update(
        status=S.PUBLISHING, updated_at=timezone.now() - timedelta(hours=1)
    )
    tasks.dispatch_due_targets()
    target.refresh_from_db()
    assert target.status == S.FAILED and "Check the platform" in target.last_error
