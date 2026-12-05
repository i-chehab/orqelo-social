"""Evergreen / repeating posts (apps/posts/repeat.py)."""
import zoneinfo
from datetime import datetime, timedelta
from unittest import mock

import pytest
from django.utils import timezone

from apps.accounts.models import SocialAccount
from apps.posts import repeat
from apps.posts.models import Post, PostActivity, PostMedia, PostTarget
from apps.posts.tasks import spawn_repeats

pytestmark = pytest.mark.django_db
S = PostTarget.Status
BEIRUT = zoneinfo.ZoneInfo("Asia/Beirut")


def went_out(post, status=S.PUBLISHED):
    post.targets.update(status=status, published_at=post.scheduled_at)


def make(api, account, when, **extra):
    r = api().post("/api/v1/posts/", {"caption": "Evergreen", "account_ids": [account.id],
                                      "scheduled_at": when.isoformat(), **extra}, format="json")
    assert r.status_code == 201, r.json()
    return Post.objects.get(id=r.json()["id"])


def test_copy_same_wall_time_across_dst(api, tenant, li_account, image):
    tenant.timezone = "Asia/Beirut"
    tenant.save()
    # Saturday 2027-03-20 09:00 Beirut (UTC+2); Lebanon moves to UTC+3 on the last Sunday of March.
    first = datetime(2027, 3, 20, 9, 0, tzinfo=BEIRUT)
    with mock.patch("django.utils.timezone.now", return_value=first - timedelta(days=1)):
        post = make(api, li_account, first, repeat_weeks=2, media_ids=[image.id],
                    media_alt={str(image.id): "Our cup"})
        went_out(post)
        assert spawn_repeats() == 1
        assert spawn_repeats() == 0  # never twice
    copy = Post.objects.get(repeated_from=post)
    local = copy.scheduled_at.astimezone(BEIRUT)
    assert (local.year, local.month, local.day, local.hour, local.minute) == (2027, 4, 3, 9, 0)
    assert copy.repeat_weeks == 2 and copy.caption == "Evergreen"
    assert list(copy.targets.values_list("status", flat=True)) == [S.SCHEDULED]
    assert PostMedia.objects.get(post=copy).alt_text == "Our cup"
    assert PostActivity.objects.filter(post=post, action="repeated").exists()
    assert PostActivity.objects.get(post=copy, action="created").detail["source"] == "repeat"


def test_waits_until_everything_finished_and_something_went_out(api, tenant, li_account, ig_account, image):
    post = make(api, li_account, timezone.now() + timedelta(hours=1), repeat_weeks=1)
    assert spawn_repeats() == 0  # still scheduled
    post.targets.update(status=S.FAILED)
    assert spawn_repeats() == 0  # nothing went out: the user decides (retry) first
    post.targets.update(status=S.PUBLISHED)
    assert spawn_repeats() == 1


def test_late_post_skips_past_times(api, tenant, li_account):
    post = make(api, li_account, timezone.now() + timedelta(hours=1), repeat_weeks=1)
    Post.objects.filter(id=post.id).update(scheduled_at=timezone.now() - timedelta(days=15))
    went_out(post)
    spawn_repeats()
    copy = Post.objects.get(repeated_from=post)
    assert timezone.now() < copy.scheduled_at <= timezone.now() + timedelta(weeks=1)


def test_until_reconnect_and_limits_stop_the_chain(api, tenant, li_account):
    soon = timezone.now() + timedelta(hours=1)
    a = make(api, li_account, soon, repeat_weeks=4, repeat_until=(soon + timedelta(days=10)).date().isoformat())
    went_out(a)
    spawn_repeats()
    a.refresh_from_db()
    assert a.repeat_weeks is None and not a.repeats.exists()
    assert PostActivity.objects.get(post=a, action="repeat_stopped").detail["reason"] == "until"

    b = make(api, li_account, soon, repeat_weeks=1)
    went_out(b)
    SocialAccount.objects.filter(id=li_account.id).update(status=SocialAccount.Status.NEEDS_REAUTH)
    spawn_repeats()
    assert PostActivity.objects.get(post=b, action="repeat_stopped").detail["reason"] == "accounts"
    SocialAccount.objects.filter(id=li_account.id).update(status=SocialAccount.Status.ACTIVE)

    tenant.limits = {"posts_per_month": 0}
    tenant.save()
    c = Post.objects.create(tenant=tenant, created_by="u1", caption="x", scheduled_at=soon, repeat_weeks=1)
    PostTarget.objects.create(post=c, account=li_account, status=S.PUBLISHED, publish_at=soon)
    spawn_repeats()
    stop = PostActivity.objects.get(post=c, action="repeat_stopped")
    assert stop.detail["reason"] == "limit" and "plan allows" in stop.detail["message"]


def test_stop_and_delete_copy_end_the_chain(api, tenant, li_account):
    post = make(api, li_account, timezone.now() + timedelta(hours=1), repeat_weeks=1)
    went_out(post)
    spawn_repeats()
    copy = Post.objects.get(repeated_from=post)
    # deleting the scheduled copy ends it instead of making another one
    assert api().delete(f"/api/v1/posts/{copy.id}/").status_code == 204
    post.refresh_from_db()
    assert post.repeat_weeks is None and spawn_repeats() == 0

    post2 = make(api, li_account, timezone.now() + timedelta(hours=1), repeat_weeks=1)
    went_out(post2)
    spawn_repeats()
    r = api().post(f"/api/v1/posts/{post2.id}/stop-repeat/")
    assert r.status_code == 200 and r.json()["repeat_weeks"] is None
    assert Post.objects.get(repeated_from=post2).repeat_weeks is None  # the copy goes out once more, then stops
    assert api().post(f"/api/v1/posts/{post2.id}/stop-repeat/").status_code == 409


def test_validation_and_edit_activity(api, tenant, li_account):
    r = api().post("/api/v1/posts/", {"caption": "x", "account_ids": [li_account.id], "repeat_weeks": 0},
                   format="json")
    assert r.status_code == 400 and "repeat_weeks" in r.json()
    r = api().post("/api/v1/posts/", {"caption": "x", "account_ids": [li_account.id],
                                      "repeat_until": "2020-01-01"}, format="json")
    assert r.status_code == 400 and "repeat_until" in r.json()
    post = make(api, li_account, timezone.now() + timedelta(hours=1))
    api().patch(f"/api/v1/posts/{post.id}/", {"repeat_weeks": 4}, format="json")
    edit = PostActivity.objects.filter(post=post, action="edited").last()
    assert "repeat" in edit.detail["changes"]


def test_approved_copy_stays_approved(api, tenant, li_account):
    tenant.require_approval = True
    tenant.save()
    post = make(api, li_account, timezone.now() + timedelta(hours=1), repeat_weeks=1)  # no perms claim: approver
    assert post.approval == "approved"
    went_out(post)
    spawn_repeats()
    copy = Post.objects.get(repeated_from=post)
    assert copy.approval == "approved" and copy.targets.get().status == S.SCHEDULED
