from datetime import datetime, time
from zoneinfo import ZoneInfo

import pytest

from apps.posts.models import Post, PostTarget
from apps.slots.logic import next_free_slot
from apps.slots.models import QueueSlot

pytestmark = pytest.mark.django_db
BEIRUT = ZoneInfo("Asia/Beirut")
# Friday 4 Dec 2026, 20:30 in Beirut
NOW = datetime(2026, 12, 4, 20, 30, tzinfo=BEIRUT)


def slot(tenant, weekday, hh, mm=0, tz="Asia/Beirut"):
    return QueueSlot.objects.create(tenant=tenant, weekday=weekday, time=time(hh, mm), timezone=tz)


def test_no_slots_returns_none(tenant, ig_account):
    assert next_free_slot(tenant, [ig_account.id], now=NOW) is None


def test_picks_next_occurrence_in_slot_timezone(tenant, ig_account):
    slot(tenant, 0, 18)  # Monday 18:00
    slot(tenant, 4, 9)   # Friday 09:00 (already passed today)
    got = next_free_slot(tenant, [ig_account.id], now=NOW)
    assert got == datetime(2026, 12, 7, 18, 0, tzinfo=BEIRUT)


def test_same_day_later_slot(tenant, ig_account):
    slot(tenant, 4, 21)  # Friday 21:00, later today
    assert next_free_slot(tenant, [ig_account.id], now=NOW) == datetime(2026, 12, 4, 21, 0, tzinfo=BEIRUT)


def test_skips_slots_taken_by_these_accounts(tenant, ig_account, li_account):
    slot(tenant, 0, 18)
    taken = datetime(2026, 12, 7, 18, 0, tzinfo=BEIRUT)
    post = Post.objects.create(tenant=tenant, created_by="u", scheduled_at=taken)
    PostTarget.objects.create(post=post, account=ig_account, status="scheduled", publish_at=taken)
    # IG is busy at Monday 18:00 -> next Monday
    assert next_free_slot(tenant, [ig_account.id], now=NOW) == datetime(2026, 12, 14, 18, 0, tzinfo=BEIRUT)
    # LinkedIn isn't
    assert next_free_slot(tenant, [li_account.id], now=NOW) == taken
    # editing that same post doesn't block itself
    assert next_free_slot(tenant, [ig_account.id], exclude_post_id=post.id, now=NOW) == taken


def test_cancelled_posts_free_the_slot(tenant, ig_account):
    slot(tenant, 0, 18)
    when = datetime(2026, 12, 7, 18, 0, tzinfo=BEIRUT)
    post = Post.objects.create(tenant=tenant, created_by="u", scheduled_at=when)
    PostTarget.objects.create(post=post, account=ig_account, status="cancelled", publish_at=when)
    assert next_free_slot(tenant, [ig_account.id], now=NOW) == when


def test_slots_api_replace_and_next(api, ig_account):
    c = api()
    r = c.put("/api/v1/queue/slots/", [
        {"weekday": 0, "time": "18:00", "timezone": "Asia/Beirut"},
        {"weekday": 0, "time": "18:00", "timezone": "Asia/Beirut"},  # duplicate collapses
        {"weekday": 3, "time": "09:30", "timezone": "Asia/Beirut"},
    ], format="json")
    assert r.status_code == 200 and len(r.json()) == 2
    nxt = c.get("/api/v1/queue/next/", {"account_ids": str(ig_account.id)}).json()
    assert nxt["scheduled_at"] is not None
    assert c.put("/api/v1/queue/slots/", [], format="json").json() == []
    assert c.get("/api/v1/queue/next/", {"account_ids": str(ig_account.id)}).json() == {"scheduled_at": None}


def test_slots_api_validation(api):
    r = api().put("/api/v1/queue/slots/", [{"weekday": 7, "time": "18:00", "timezone": "Mars/Base"}],
                  format="json")
    assert r.status_code == 400


def test_next_ignores_other_tenants_accounts(api, ig_account):
    api("t2").put("/api/v1/queue/slots/", [{"weekday": 0, "time": "18:00", "timezone": "UTC"}], format="json")
    # t2 passes t1's account id: it's filtered out, so nothing blocks, but nothing leaks either
    r = api("t2").get("/api/v1/queue/next/", {"account_ids": str(ig_account.id)})
    assert r.status_code == 200
