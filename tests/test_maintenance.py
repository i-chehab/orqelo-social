from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from apps.accounts.models import Platform, SocialAccount
from apps.posts.models import MediaAsset, Post, PostMedia, PostTarget
from apps.publishing import tasks
from apps.publishing.adapters import DeferError
from apps.publishing.adapters.facebook import FacebookPageAdapter

pytestmark = pytest.mark.django_db
S = PostTarget.Status


def test_token_health_flags_only_unrefreshable_expired(tenant):
    past = timezone.now() - timedelta(minutes=1)
    li = SocialAccount.objects.create(tenant=tenant, platform=Platform.LINKEDIN, external_id="a",
                                      access_token="t", token_expires_at=past)
    yt = SocialAccount.objects.create(tenant=tenant, platform=Platform.YOUTUBE, external_id="b",
                                      access_token="t", refresh_token="r", token_expires_at=past)
    fb = SocialAccount.objects.create(tenant=tenant, platform=Platform.FACEBOOK, external_id="c",
                                      access_token="t", token_expires_at=None)
    assert tasks.token_health_sweep() == 1
    statuses = {a.id: a.status for a in SocialAccount.objects.all()}
    assert statuses[li.id] == "needs_reauth"
    assert statuses[yt.id] == statuses[fb.id] == "active"


def test_cleanup_removes_only_old_orphans(tenant, image):
    old = MediaAsset.objects.create(tenant=tenant, kind="image", storage_key="t1/old.jpg",
                                    public_url="https://cdn/old.jpg", mime_type="image/jpeg")
    MediaAsset.objects.filter(id__in=[old.id, image.id]).update(
        created_at=timezone.now() - timedelta(days=30))
    post = Post.objects.create(tenant=tenant, created_by="u")
    PostMedia.objects.create(post=post, asset=image, position=0)  # attached: keep
    fresh = MediaAsset.objects.create(tenant=tenant, kind="image", storage_key="t1/new.jpg",
                                      public_url="https://cdn/new.jpg", mime_type="image/jpeg")
    with mock.patch("apps.posts.storage.delete") as delete:
        assert tasks.cleanup_orphan_media() == 1
    delete.assert_called_once_with("t1/old.jpg")
    assert set(MediaAsset.objects.values_list("id", flat=True)) == {image.id, fresh.id}


def test_cleanup_keeps_row_if_storage_delete_fails(tenant):
    a = MediaAsset.objects.create(tenant=tenant, kind="image", storage_key="k",
                                  public_url="https://cdn/k", mime_type="image/jpeg")
    MediaAsset.objects.filter(id=a.id).update(created_at=timezone.now() - timedelta(days=30))
    with mock.patch("apps.posts.storage.delete", side_effect=RuntimeError("s3 down")):
        assert tasks.cleanup_orphan_media() == 0
    assert MediaAsset.objects.filter(id=a.id).exists()


@pytest.fixture
def page(tenant):
    return SocialAccount.objects.create(tenant=tenant, platform=Platform.FACEBOOK,
                                        external_id="P1", access_token="PT")


def reel_target(tenant, page, video, status=S.QUEUED, published_at=None):
    post = Post.objects.create(tenant=tenant, created_by="u", format="reel")
    PostMedia.objects.create(post=post, asset=video, position=0)
    return PostTarget.objects.create(post=post, account=page, status=status,
                                     published_at=published_at)


def test_reel_quota_defers(tenant, page, video, settings):
    settings.FACEBOOK_REELS_PER_DAY = 2
    now = timezone.now()
    reel_target(tenant, page, video, S.PUBLISHED, now - timedelta(hours=20))
    reel_target(tenant, page, video, S.PUBLISHED, now - timedelta(hours=2))
    reel_target(tenant, page, video, S.PUBLISHED, now - timedelta(hours=30))  # outside window
    t = reel_target(tenant, page, video)
    with pytest.raises(DeferError) as exc:
        FacebookPageAdapter(page).publish(t)
    # oldest in-window publish frees its slot in about 4 hours
    assert 4 * 3600 - 120 < exc.value.retry_in < 4 * 3600 + 120


def test_task_reschedules_deferred_without_counting_attempt(tenant, page, video):
    t = reel_target(tenant, page, video)
    adapter = mock.Mock()
    adapter.publish.side_effect = DeferError("limit", 600)
    with mock.patch.object(tasks, "get_adapter", return_value=adapter):
        assert tasks.publish_target(t.id) == "deferred"
    t.refresh_from_db()
    assert t.status == S.SCHEDULED and t.attempts == 0
    assert timezone.now() + timedelta(seconds=540) < t.publish_at < timezone.now() + timedelta(seconds=660)


def test_broker_eviction_warning(caplog, settings):
    from unittest import mock as m

    from config import celery as c
    settings.CELERY_BROKER_URL = "redis://x:6379/0"
    with m.patch.object(c, "broker_eviction_policy", return_value="allkeys-lru"):
        c.warn_if_broker_evicts()
    assert "allkeys-lru" in caplog.text
    caplog.clear()
    with m.patch.object(c, "broker_eviction_policy", return_value="noeviction"):
        c.warn_if_broker_evicts()
    assert caplog.text == ""
