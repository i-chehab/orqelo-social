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
    # More accounts connected than the plan allows (e.g. after the trial moved
    # to the free plan): nothing new is scheduled until some are disconnected.
    acc_limit = tenant.limit("accounts")
    if acc_limit is not None:
        n = accounts_used(tenant)
        if n > acc_limit:
            raise LimitReached(
                "accounts", acc_limit,
                f"Your plan allows {acc_limit} connected accounts and {n} are connected. "
                "Disconnect some, or choose a plan, to schedule new posts.",
            )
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


# ----------------------------------------------------------- warnings
NEAR = 0.8  # warn at 80%
LIMIT_NEAR = "plan.limit_near"
LIMIT_REACHED = "plan.limit_reached"
MONTHLY = ("posts_per_month", "ai_captions_per_month")


def level(used: int, limit: int | None) -> str:
    """"" (fine, unlimited, or not in the plan at all: 0), "near" (>= 80%) or "full" (at or over)."""
    if limit is None or limit == 0:
        return ""
    if used >= limit:
        return "full"
    return "near" if used >= limit * NEAR else ""


def warnings(tenant: Tenant, u: dict | None = None) -> list[dict]:
    """Limits at 80% or more, for banners. Months are UTC."""
    if u is None:
        if not any(tenant.limit(k) is not None for k in ("accounts", *MONTHLY)):
            return []
        u = usage(tenant)
    period = timezone.now().astimezone(dt_timezone.utc).strftime("%Y-%m")
    out = []
    for key, v in u.items():
        lv = level(v["used"], v["limit"])
        if lv:
            out.append({"key": key, "used": v["used"], "limit": v["limit"], "level": lv,
                        "period": period if key in MONTHLY else ""})
    return out


def notify(tenant: Tenant) -> None:
    """Tell Orqelo once per limit, level and month when a limit hits 80% or 100%.
    For accounts, dropping back under 80% clears the record so the next
    crossing warns again."""
    from apps.events.webhooks import emit

    from .models import LimitAlert

    if not any(tenant.limit(k) is not None for k in ("accounts", *MONTHLY)):
        return
    now = warnings(tenant)
    if not any(w["key"] == "accounts" for w in now):
        LimitAlert.objects.filter(tenant=tenant, key="accounts").delete()
    for w in now:
        levels = ["near", "full"] if w["level"] == "full" else ["near"]
        for lv in levels:
            _, created = LimitAlert.objects.get_or_create(tenant=tenant, key=w["key"], period=w["period"], level=lv)
            # Jumping straight past 100% sends only "reached".
            if created and (lv == w["level"]):
                emit(tenant, LIMIT_REACHED if lv == "full" else LIMIT_NEAR,
                     {k: w[k] for k in ("key", "used", "limit", "period")})


def notify_later(tenant: Tenant) -> None:
    """notify() after the current transaction commits; never breaks the caller."""
    from django.db import transaction
    import logging

    def run():
        try:
            notify(tenant)
        except Exception:
            logging.getLogger(__name__).exception("Limit warning check failed")

    transaction.on_commit(run)
