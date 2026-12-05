"""Emails to the people of studio workspaces about what needs them.
(Orqelo workspaces get webhooks instead; Orqelo notifies its users.)

Hooked into webhooks.emit, so every event Orqelo would get becomes an email
here. Each person can turn the groups off on their account page.
"""

import logging

from django.conf import settings
from django.core.cache import cache
from django.db import transaction

from . import messaging
from .models import Membership, User

log = logging.getLogger(__name__)
R = Membership.Role
MANAGERS = (R.OWNER, R.ADMIN)
GROUPS = ("problems", "approvals", "plan")  # preference keys

# event -> (preference group, who, email kind)
ROUTES = {
    "post_target.failed": ("problems", "managers+author", "post_failed"),
    "account.needs_reauth": ("problems", "managers", "reconnect"),
    "post.approval_requested": ("approvals", "managers", "approval_requested"),
    "post.approved": ("approvals", "author", "approved"),
    "post.rejected": ("approvals", "author", "rejected"),
    "plan.limit_near": ("plan", "managers", "limit_near"),
    "plan.limit_reached": ("plan", "managers", "limit_reached"),
    "plan.trial_ending": ("plan", "owner", "trial_ending"),
    "plan.trial_ended": ("plan", "owner", "trial_ended"),
    "plan.moved_to_free": ("plan", "owner", "moved_to_free"),
}
LIMIT_NAMES = {
    "en": {"accounts": "connected accounts", "posts_per_month": "posts this month",
           "ai_captions_per_month": "AI captions this month", "seats": "people"},
    "ar": {"accounts": "الحسابات المربوطة", "posts_per_month": "منشورات هذا الشهر",
           "ai_captions_per_month": "نصوص الذكاء الاصطناعي هذا الشهر", "seats": "الأشخاص"},
}


def wants(user: User, group: str) -> bool:
    return (user.email_prefs or {}).get(group, True) is not False


def recipients(tenant, who: str, data: dict) -> list[User]:
    ms = Membership.objects.select_related("user").filter(tenant=tenant, user__is_active=True)
    out: dict[int, User] = {}
    if "managers" in who:
        out.update({m.user_id: m.user for m in ms if m.role in MANAGERS})
    if who == "owner":
        out.update({m.user_id: m.user for m in ms if m.role == R.OWNER})
    author = data.get("author_id")
    if "author" in who and not author and data.get("post_id"):
        from apps.posts.models import Post
        author = Post.objects.filter(id=data["post_id"], tenant=tenant).values_list("created_by", flat=True).first()
    if "author" in who and str(author or "").isdigit():
        m = ms.filter(user_id=int(author)).first()
        if m:
            out[m.user_id] = m.user
    return [u for u in out.values() if u.email]


def link_for(event: str, data: dict) -> str:
    if data.get("post_id"):
        return messaging.app_url(f"/posts?open={data['post_id']}")
    if event == "account.needs_reauth":
        return messaging.app_url("/accounts")
    return messaging.app_url("/billing")


def fmt(event: str, data: dict, locale: str) -> dict:
    caption = (data.get("caption_preview") or "").strip()[:80]
    return {
        "account": data.get("account_name") or data.get("platform") or "",
        "caption": caption or ("(بلا نص)" if locale == "ar" else "(no caption)"),
        "error": (data.get("error") or "")[:300],
        "note": data.get("note") or "",
        "author": data.get("author_name") or "",
        "approver": data.get("approver_name") or "",
        "what": LIMIT_NAMES[locale].get(data.get("key", ""), data.get("key", "")),
        "used": data.get("used", ""), "limit": data.get("limit", ""), "days": data.get("days", ""),
        "why": WHY[locale].get(data.get("reason", ""), ""),
        "limits": limits_text(data.get("limits") or {}, locale),
    }


WHY = {
    "en": {"trial": "Your free trial has ended.", "unpaid": "Your plan wasn't renewed."},
    "ar": {"trial": "انتهت تجربتك المجانية.", "unpaid": "لم تُجدَّد خطتك."},
}
LIMIT_UNITS = {  # "label: n" reads right for any number, in both languages
    "en": {"accounts": "connected accounts", "posts_per_month": "posts a month",
           "ai_captions_per_month": "AI captions a month", "seats": "people"},
    "ar": {"accounts": "الحسابات المربوطة", "posts_per_month": "المنشورات شهرياً",
           "ai_captions_per_month": "نصوص الذكاء الاصطناعي شهرياً", "seats": "الأشخاص"},
}


def limits_text(limits: dict, locale: str) -> str:
    units = LIMIT_UNITS[locale]
    parts = [f"{units[k]}: {v}" for k, v in limits.items() if k in units and isinstance(v, int) and v > 0]
    if limits.get("ai_captions_per_month") == 0:
        parts.append("no AI captions" if locale == "en" else "بدون نصوص الذكاء الاصطناعي")
    return (", " if locale == "en" else "، ").join(parts)


def on_event(tenant, event: str, data: dict) -> None:
    """Called for every webhook event; emails studio workspaces' people."""
    if getattr(tenant, "source", "") != "studio" or event not in ROUTES:
        return
    group, who, kind = ROUTES[event]
    if event == "post_target.failed":
        # One email per post per hour, even when several accounts fail.
        key = f"notify:failed:{tenant.id}:{data.get('post_id')}"
        if not cache.add(key, 1, 3600):
            return
    for user in recipients(tenant, who, data):
        if not wants(user, group):
            continue
        loc = user.locale if user.locale in ("en", "ar") else "en"
        messaging.send_email(kind, user.email, link_for(event, data), loc, workspace=tenant.name, **fmt(event, data, loc))


def safe_on_event(tenant, event: str, data: dict) -> None:
    try:
        with transaction.atomic():
            on_event(tenant, event, data)
    except Exception:
        log.exception("Could not queue %s emails", event)
