"""Plan limits (set by Orqelo per tenant, see Tenant.limits)."""

from datetime import datetime, timezone as dt_timezone

from django.utils import timezone

from .models import Tenant

COUNTED_TARGET_STATUSES = ("scheduled", "queued", "publishing", "processing", "published", "in_inbox", "failed")


class LimitReached(Exception):
    def __init__(self, key: str, limit: int, message: str):
        super().__init__(message)
        self.key, self.limit = key, limit


def month_bounds(when: datetime) -> tuple[datetime, datetime]:
    start = when.astimezone(dt_timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    return start, end


def accounts_used(tenant: Tenant) -> int:
    from apps.accounts.models import SocialAccount
    return SocialAccount.objects.filter(tenant=tenant).count()


def posts_used(tenant: Tenant, when: datetime, exclude_post_id: int | None = None) -> int:
    """Posts per account (targets) whose publish time falls in when's month (UTC)."""
    from apps.posts.models import PostTarget
    start, end = month_bounds(when)
    qs = PostTarget.objects.filter(
        post__tenant=tenant, publish_at__gte=start, publish_at__lt=end,
        status__in=COUNTED_TARGET_STATUSES,
    )
    if exclude_post_id:
        qs = qs.exclude(post_id=exclude_post_id)
    return qs.count()


def check_posts(tenant: Tenant, when: datetime, adding: int, exclude_post_id: int | None = None) -> None:
    limit = tenant.limit("posts_per_month")
    if limit is None:
        return
    used = posts_used(tenant, when, exclude_post_id)
    if used + adding > limit:
        raise LimitReached(
            "posts_per_month", limit,
            f"Your plan allows {limit} posts per month (each account counts once). "
            f"{used} are already scheduled or sent for {when:%B %Y}.",
        )


def ai_used(tenant: Tenant, now: datetime | None = None) -> int:
    from apps.ai.models import AIUsage
    start, end = month_bounds(now or timezone.now())
    return AIUsage.objects.filter(tenant=tenant, created_at__gte=start, created_at__lt=end).count()


def usage(tenant: Tenant) -> dict:
    now = timezone.now()
    return {
        "accounts": {"used": accounts_used(tenant), "limit": tenant.limit("accounts")},
        "posts_per_month": {"used": posts_used(tenant, now), "limit": tenant.limit("posts_per_month")},
        "ai_captions_per_month": {"used": ai_used(tenant, now), "limit": tenant.limit("ai_captions_per_month")},
    }
