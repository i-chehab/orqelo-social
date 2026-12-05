import zoneinfo
from datetime import time, timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Platform, SocialAccount
from apps.posts.models import Post, PostTarget
from apps.slots.models import QueueSlot

from .test_analytics import _at

pytestmark = pytest.mark.django_db
TZ = zoneinfo.ZoneInfo("Asia/Beirut")


@pytest.fixture
def yt(tenant):
    tenant.timezone = "Asia/Beirut"
    tenant.save()
    return SocialAccount.objects.create(tenant=tenant, platform=Platform.YOUTUBE, external_id="UC1",
                                        display_name="Acme TV", access_token="t")


def seed(tenant, acc):
    base = (timezone.now() - timedelta(days=30)).astimezone(TZ).replace(minute=5, second=0, microsecond=0)
    for d in range(8):
        _at(tenant, acc, (base + timedelta(days=d)).replace(hour=9), 5)
    good = (base + timedelta(days=1)).replace(hour=19)
    _at(tenant, acc, good, 50)
    _at(tenant, acc, good + timedelta(days=7), 70)
    return good.weekday()


def get(api, ids, **q):
    r = api().get("/api/v1/queue/best/", {"account_ids": ",".join(map(str, ids)), **q})
    assert r.status_code == 200, r.content
    return r.json()


def test_best_time_picks_soonest_free_best_slot(api, tenant, yt):
    wd = seed(tenant, yt)
    body = get(api, [yt.id])
    when = timezone.datetime.fromisoformat(body["scheduled_at"]).astimezone(TZ)
    assert body["source"] == "best_time" and body["slot"]["hour"] == 19 and body["slot"]["weekday"] == wd
    assert (when.weekday(), when.hour, when.minute) == (wd, 19, 0)
    assert timezone.now() < when <= timezone.now() + timedelta(days=8)

    # Taken by another post on that account: the next week's one.
    post = Post.objects.create(tenant=tenant, created_by="u", caption="x")
    PostTarget.objects.create(post=post, account=yt, status="scheduled", publish_at=when)
    later = timezone.datetime.fromisoformat(get(api, [yt.id])["scheduled_at"]).astimezone(TZ)
    assert later != when
    # ...unless that's the post being edited.
    again = get(api, [yt.id], exclude_post=post.id)["scheduled_at"]
    assert timezone.datetime.fromisoformat(again) == when


def test_falls_back_to_queue_then_none(api, tenant, yt):
    assert get(api, [yt.id]) == {"scheduled_at": None, "source": "none", "slot": None}
    QueueSlot.objects.create(tenant=tenant, weekday=0, time=time(10, 0), timezone="Asia/Beirut")
    body = get(api, [yt.id])
    assert body["source"] == "queue" and body["slot"] is None
    assert timezone.datetime.fromisoformat(body["scheduled_at"]).astimezone(TZ).weekday() == 0


def test_uses_workspace_data_when_accounts_have_too_little(api, tenant, yt):
    seed(tenant, yt)
    other = SocialAccount.objects.create(tenant=tenant, platform=Platform.LINKEDIN, external_id="urn:x",
                                         display_name="Me", access_token="t")
    assert get(api, [other.id])["source"] == "best_time"
    assert get(api, [999999])["source"] == "best_time"  # unknown IDs are ignored
    assert api("t2").get("/api/v1/queue/best/", {"account_ids": str(yt.id)}).json()["source"] == "none"
