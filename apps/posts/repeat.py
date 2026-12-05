"""Evergreen posts: schedule the next copy once a repeating post has gone out.

A beat task looks for posts with repeat_weeks whose targets are all finished
(at least one actually posted) and that have no copy yet, and creates the copy
the same weekday and wall-clock time N weeks later in the business time zone
(so a 9:00 post stays at 9:00 across daylight-saving changes). If that time
has already passed (e.g. the post went out late), it moves forward in N-week
steps. Accounts that need reconnecting, plan limits and repeat_until stop the
chain, with an activity entry saying why.
"""
from __future__ import annotations

import logging
import zoneinfo
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import SocialAccount
from apps.publishing.adapters import get_adapter
from apps.publishing.adapters.base import PermanentError
from apps.tenants.limits import LimitReached, check_posts

from . import activity
from .models import Post, PostMedia, PostTarget

log = logging.getLogger(__name__)
S = PostTarget.Status
FINISHED = {S.PUBLISHED, S.IN_INBOX, S.FAILED, S.CANCELLED}
WENT_OUT = {S.PUBLISHED, S.IN_INBOX}
MAX_WEEKS = 52


def tz_of(tenant) -> zoneinfo.ZoneInfo:
    try:
        return zoneinfo.ZoneInfo(tenant.timezone or "UTC")
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return zoneinfo.ZoneInfo("UTC")


def next_time(post: Post, now: datetime | None = None) -> datetime:
    """Same weekday and wall time, repeat_weeks later; skipping past times."""
    now = now or timezone.now()
    tz = tz_of(post.tenant)
    local = post.scheduled_at.astimezone(tz)
    step = timedelta(weeks=post.repeat_weeks)
    nxt = local + step  # aware + timedelta is wall-clock arithmetic for zoneinfo
    while nxt.astimezone(zoneinfo.ZoneInfo("UTC")) <= now:
        nxt += step
    return nxt.astimezone(zoneinfo.ZoneInfo("UTC"))


def due():
    """Repeating posts that are finished and have no copy yet."""
    return (
        Post.objects.filter(repeat_weeks__isnull=False, scheduled_at__isnull=False,
                            repeats__isnull=True, targets__status__in=WENT_OUT)
        .exclude(targets__status__in=[s for s in S.values if s not in FINISHED])
        .distinct()
    )


def stop(post: Post, reason: str, message: str = "") -> None:
    post.repeat_weeks = None
    post.save(update_fields=["repeat_weeks", "updated_at"])
    activity.record(post, activity.A.REPEAT_STOPPED, None, reason=reason,
                    **({"message": message} if message else {}))


def spawn(post_id: int) -> Post | None:
    """Create the next copy of one post. Returns it, or None if the chain stopped
    or another worker got there first."""
    with transaction.atomic():
        post = (Post.objects.select_for_update().select_related("tenant")
                .filter(id=post_id, repeat_weeks__isnull=False).first())
        if post is None or post.repeats.exists():
            return None
        if not post.tenant.is_active:
            return None
        nxt = next_time(post)
        tz = tz_of(post.tenant)
        if post.repeat_until and nxt.astimezone(tz).date() > post.repeat_until:
            stop(post, "until")
            return None
        targets = list(post.targets.select_related("account"))
        live = [t for t in targets if t.account.status == SocialAccount.Status.ACTIVE]
        if not live:
            stop(post, "accounts")
            return None
        try:
            check_posts(post.tenant, nxt, len(live))
        except LimitReached as exc:
            stop(post, "limit", str(exc))
            return None

        # Same content as the original, so checking the original's targets is
        # checking the copy's.
        ok, skipped = [], []
        for t in live:
            try:
                get_adapter(t.account).validate(t)
                ok.append(t)
            except PermanentError as exc:
                skipped.append(f"{t.account.display_name or t.account.platform}: {exc}")
        if not ok:
            stop(post, "invalid", "; ".join(skipped))
            return None

        copy = Post.objects.create(
            tenant=post.tenant, created_by=post.created_by, created_by_name=post.created_by_name,
            format=post.format, caption=post.caption, scheduled_at=nxt, utm_campaign=post.utm_campaign,
            repeat_weeks=post.repeat_weeks, repeat_until=post.repeat_until, repeated_from=post,
            # Same content as what was approved (or didn't need approval).
            approval=post.approval if post.approval in (Post.Approval.NONE, Post.Approval.APPROVED) else "",
            approval_by=post.approval_by, approval_by_name=post.approval_by_name,
            approval_at=post.approval_at,
        )
        PostMedia.objects.bulk_create([
            PostMedia(post=copy, asset_id=pm.asset_id, position=pm.position, alt_text=pm.alt_text)
            for pm in post.postmedia_set.all()
        ])
        PostTarget.objects.bulk_create([
            PostTarget(post=copy, account=t.account, options=t.options, caption_override=t.caption_override,
                       status=S.SCHEDULED, publish_at=nxt)
            for t in ok
        ])
        activity.record(copy, activity.A.CREATED, None, scheduled_at=nxt.isoformat(), source="repeat",
                        **({"skipped": skipped} if skipped else {}))
        activity.record(post, activity.A.REPEATED, None, post_id=copy.id, scheduled_at=nxt.isoformat())
        from apps.tenants.limits import notify_later
        notify_later(post.tenant)
        return copy


def stop_by_user(post: Post, user) -> int:
    """Stop repeating this post and its copy that hasn't gone out yet."""
    n = 0
    for p in [post, *post.repeats.all()]:
        if p.repeat_weeks is not None:
            p.repeat_weeks = None
            p.save(update_fields=["repeat_weeks", "updated_at"])
            n += 1
    if n:
        activity.record(post, activity.A.REPEAT_STOPPED, user, reason="user")
    return n


def before_delete(post: Post, user) -> None:
    """Deleting the next copy of a repeating post ends the chain; without this
    the original would have no copy and get a new one on the next run."""
    parent = post.repeated_from
    if parent is not None and parent.repeat_weeks is not None:
        parent.repeat_weeks = None
        parent.save(update_fields=["repeat_weeks", "updated_at"])
        activity.record(parent, activity.A.REPEAT_STOPPED, user, reason="deleted")
