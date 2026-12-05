from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.posts.models import PostTarget

from .models import QueueSlot

LOOKAHEAD_DAYS = 8 * 7
MIN_LEAD = timedelta(minutes=2)
TAKEN_STATUSES = ("scheduled", "queued", "publishing", "processing", "published", "in_inbox")


def candidates(slots: list[QueueSlot], start: datetime, days: int = LOOKAHEAD_DAYS):
    """Yield aware datetimes for every slot occurrence from `start`, in order."""
    found = []
    for slot in slots:
        tz = ZoneInfo(slot.timezone)
        local_start: date = start.astimezone(tz).date()
        for i in range(days + 1):
            d = local_start + timedelta(days=i)
            if d.weekday() != slot.weekday:
                continue
            when = datetime.combine(d, slot.time, tzinfo=tz)
            if when >= start:
                found.append(when)
    yield from sorted(set(found))


def next_free_slot(tenant, account_ids: list[int], exclude_post_id: int | None = None,
                   now: datetime | None = None) -> datetime | None:
    """Earliest slot occurrence where none of `account_ids` already has a post."""
    found = next_free_slots(tenant, account_ids, 1, exclude_post_id=exclude_post_id, now=now)
    return found[0] if found else None


def next_free_slots(tenant, account_ids: list[int], n: int, exclude_post_id: int | None = None,
                    now: datetime | None = None) -> list[datetime]:
    """The next `n` free slot occurrences (fewer if the queue runs out within
    LOOKAHEAD_DAYS), in order."""
    slots = list(QueueSlot.objects.filter(tenant=tenant))
    if not slots or n <= 0:
        return []
    start = (now or timezone.now()) + MIN_LEAD
    taken_qs = PostTarget.objects.filter(
        account_id__in=account_ids, status__in=TAKEN_STATUSES,
        publish_at__gte=start, publish_at__lt=start + timedelta(days=LOOKAHEAD_DAYS + 1),
    )
    if exclude_post_id:
        taken_qs = taken_qs.exclude(post_id=exclude_post_id)
    utc = ZoneInfo("UTC")

    def minute(dt: datetime) -> datetime:
        return dt.astimezone(utc).replace(second=0, microsecond=0)

    taken = {minute(t) for t in taken_qs.values_list("publish_at", flat=True)}
    out: list[datetime] = []
    for when in candidates(slots, start):
        if minute(when) not in taken:
            out.append(when)
            if len(out) == n:
                break
    return out


# ------------------------------------------------------------- best time
BEST_LOOKBACK_DAYS = 90
BEST_SEARCH_DAYS = 14
BEST_MIN_LEAD = timedelta(minutes=15)


def best_free_time(tenant, account_ids: list[int], exclude_post_id: int | None = None,
                   now: datetime | None = None) -> tuple[datetime | None, dict | None]:
    """The soonest free time in the tenant's best weekday/hour slot
    (analytics best_times, in the business time zone), and that slot.

    Uses the selected accounts' own measured posts when there are enough,
    otherwise the whole workspace's. (None, None) when there isn't enough data.
    """
    from apps.analytics.api import BEST_MIN_POSTS, best_times, published_targets_for, row_for, tenant_tz

    now = now or timezone.now()
    tz, _ = tenant_tz(tenant)
    targets = list(published_targets_for(tenant, now - timedelta(days=BEST_LOOKBACK_DAYS), now))
    own = [t for t in targets if t.account_id in set(account_ids)]
    pool = own if sum(1 for t in own if t.metrics.all()) >= BEST_MIN_POSTS else targets
    slots = best_times([row_for(t) for t in pool], tz)
    if not slots:
        return None, None
    start = now + BEST_MIN_LEAD
    taken_qs = PostTarget.objects.filter(
        account_id__in=account_ids, status__in=TAKEN_STATUSES,
        publish_at__gte=start, publish_at__lt=start + timedelta(days=BEST_SEARCH_DAYS + 1))
    if exclude_post_id:
        taken_qs = taken_qs.exclude(post_id=exclude_post_id)
    utc = ZoneInfo("UTC")
    taken = {t.astimezone(utc).replace(second=0, microsecond=0) for t in taken_qs.values_list("publish_at", flat=True)}
    local_today = start.astimezone(tz).date()
    # The best slot first; a lower-ranked one only when the best is booked
    # for the whole search window.
    for s in slots:
        for i in range(BEST_SEARCH_DAYS + 1):
            d = local_today + timedelta(days=i)
            if d.weekday() != s["weekday"]:
                continue
            when = datetime(d.year, d.month, d.day, s["hour"], tzinfo=tz)
            if when >= start and when.astimezone(utc) not in taken:
                return when, s
    return None, None
