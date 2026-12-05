from datetime import time, timedelta

import pytest
from django.utils import timezone

from apps.posts.models import MediaAsset, Post, PostTarget
from apps.slots.models import QueueSlot

pytestmark = pytest.mark.django_db
URL = "/api/v1/posts/bulk-create/"


def images(tenant, n):
    return [MediaAsset.objects.create(tenant=tenant, kind="image", storage_key=f"b{i}", public_url=f"https://cdn/b{i}.jpg",
                                      mime_type="image/jpeg", width=1080, height=1080) for i in range(n)]


def test_queue_mode(api, tenant, li_account):
    for wd in range(7):
        QueueSlot.objects.create(tenant=tenant, weekday=wd, time=time(10, 0), timezone="UTC")
    imgs = images(tenant, 3)
    body = {"account_ids": [li_account.id], "mode": "queue",
            "items": [{"media_ids": [m.id], "caption": f"Pic {i}"} for i, m in enumerate(imgs)]}
    preview = api().post(URL, {**body, "dry_run": True}, format="json").json()
    assert len(preview["times"]) == 3 and preview["created"] == [] and Post.objects.count() == 0
    r = api().post(URL, body, format="json")
    assert r.status_code == 201, r.json()
    posts = Post.objects.order_by("scheduled_at")
    assert [p.caption for p in posts] == ["Pic 0", "Pic 1", "Pic 2"]
    gaps = [(b.scheduled_at - a.scheduled_at) for a, b in zip(posts, posts[1:])]
    assert gaps == [timedelta(days=1)] * 2
    assert all(t.status == "scheduled" for t in PostTarget.objects.all())
    # the next bulk run continues after the taken slots
    r = api().post(URL, {**body, "dry_run": True}, format="json").json()
    assert min(r["times"]) > max(p.scheduled_at.isoformat() for p in posts)


def test_interval_and_all_or_nothing(api, tenant, li_account, ig_account):
    imgs = images(tenant, 2)
    start = (timezone.now() + timedelta(days=1)).replace(microsecond=0)
    body = {"account_ids": [ig_account.id], "mode": "interval", "start": start.isoformat(), "every_hours": 6,
            "items": [{"media_ids": [imgs[0].id]}, {"media_ids": []}]}  # Instagram needs media: second fails
    r = api().post(URL, body, format="json")
    assert r.status_code == 400 and "1" in r.json()["items"] and "0" not in r.json()["items"]
    assert Post.objects.count() == 0
    body["items"][1]["media_ids"] = [imgs[1].id]
    r = api().post(URL, body, format="json")
    assert r.status_code == 201
    times = sorted(Post.objects.values_list("scheduled_at", flat=True))
    assert times[1] - times[0] == timedelta(hours=6)


@pytest.mark.parametrize("patch,field", [
    ({"mode": "x"}, "mode"), ({"items": []}, "items"),
    ({"mode": "interval", "start": "2020-01-01T00:00:00Z", "every_hours": 2}, "start"),
    ({"mode": "interval", "start": "2099-01-01T00:00:00Z", "every_hours": 0}, "every_hours"),
])
def test_validation(api, tenant, li_account, patch, field):
    body = {"account_ids": [li_account.id], "mode": "draft", "items": [{"caption": "x"}], **patch}
    r = api().post(URL, body, format="json")
    assert r.status_code == 400 and field in r.json()


def test_queue_full_and_drafts(api, tenant, li_account):
    body = {"account_ids": [li_account.id], "mode": "queue", "items": [{"caption": "a"}]}
    r = api().post(URL, body, format="json")
    assert r.status_code == 400 and r.json()["code"] == "queue_full"
    r = api().post(URL, {**body, "mode": "draft"}, format="json")
    assert r.status_code == 201 and Post.objects.get().scheduled_at is None
