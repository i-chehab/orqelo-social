"""Monthly PDF report: what went out, how it did, compared with the month
before. Rendered with WeasyPrint (Pango/HarfBuzz, so Arabic is shaped
properly) and stored in object storage only."""
from __future__ import annotations

import io
import uuid
import zoneinfo
from datetime import date, datetime

from django.template.loader import render_to_string
from django.utils import timezone

from apps.posts import storage

from .api import (
    METRIC_KEYS, best_times, engagement, first_day_summary, hashtag_stats, latest, published_targets_for, row_for,
    tenant_tz,
)
from .models import Report

PLATFORM_NAMES = {"facebook": "Facebook", "instagram": "Instagram", "linkedin": "LinkedIn",
                  "tiktok": "TikTok", "youtube": "YouTube", "x": "X"}

T = {
    "en": {
        "title": "Monthly report", "posts": "Posts published", "measured": "with numbers",
        "by_platform": "By platform", "platform": "Platform", "views": "Views", "likes": "Likes",
        "comments": "Comments", "shares": "Shares", "saved": "Saves", "reach": "Reach",
        "vs": "Compared with the month before (first-day numbers per post)", "interactions_pp": "Interactions per post",
        "was": "was", "top": "Best posts", "post": "Post", "interactions": "Interactions",
        "best_times": "Best times to post", "hashtags": "Hashtags that worked",
        "none": "Nothing was published this month.", "not_enough": "Not enough measured posts yet.",
        "times_tz": "Times in {tz}.", "generated": "Made on {when}", "no_numbers": "no numbers yet",
        "weekdays": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        "months": ["January", "February", "March", "April", "May", "June", "July", "August", "September",
                   "October", "November", "December"],
    },
    "ar": {
        "title": "التقرير الشهري", "posts": "منشورات نُشرت", "measured": "لها أرقام",
        "by_platform": "حسب المنصة", "platform": "المنصة", "views": "المشاهدات", "likes": "الإعجابات",
        "comments": "التعليقات", "shares": "المشاركات", "saved": "الحفظ", "reach": "الوصول",
        "vs": "مقارنة بالشهر السابق (أرقام اليوم الأول لكل منشور)", "interactions_pp": "التفاعلات لكل منشور",
        "was": "كان", "top": "أفضل المنشورات", "post": "المنشور", "interactions": "التفاعلات",
        "best_times": "أفضل أوقات النشر", "hashtags": "وسوم نجحت",
        "none": "لم يُنشر شيء هذا الشهر.", "not_enough": "لا توجد منشورات كافية لها أرقام بعد.",
        "times_tz": "الأوقات بتوقيت {tz}.", "generated": "أُعدّ في {when}", "no_numbers": "لا أرقام بعد",
        "weekdays": ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"],
        "months": ["كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب", "أيلول",
                   "تشرين الأول", "تشرين الثاني", "كانون الأول"],
    },
}


def month_bounds(month: date, tz: zoneinfo.ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime(month.year, month.month, 1, tzinfo=tz)
    nxt = datetime(month.year + (month.month == 12), month.month % 12 + 1, 1, tzinfo=tz)
    return start, nxt


def previous_month(d: date) -> date:
    return date(d.year - (d.month == 1), (d.month - 2) % 12 + 1, 1)


def pct(now, before) -> int | None:
    if now is None or before in (None, 0):
        return None
    return round((now - before) / before * 100)


def build_context(tenant, month: date, language: str) -> dict:
    tz, tz_name = tenant_tz(tenant)
    t = dict(T.get(language, T["en"]))
    t["times_tz"] = t["times_tz"].format(tz=tz_name)
    start, end = month_bounds(month, tz)
    pstart, pend = month_bounds(previous_month(month), tz)
    current = list(published_targets_for(tenant, start, end))
    previous = list(published_targets_for(tenant, pstart, pend))
    rows = [row_for(x) for x in current]

    totals: dict[str, dict] = {}
    for r in rows:
        agg = totals.setdefault(r["platform"], {"posts": 0, "measured": 0})
        agg["posts"] += 1
        if r["snapshot"]:
            agg["measured"] += 1
            for k in METRIC_KEYS:
                if r["metrics"].get(k) is not None:
                    agg[k] = agg.get(k, 0) + r["metrics"][k]
    cur, prev = first_day_summary(current), first_day_summary(previous)
    comparison = []
    for plat in sorted(set(cur) | set(prev)):
        c = (cur.get(plat) or {}).get("avg", {}).get("engagement")
        p = (prev.get(plat) or {}).get("avg", {}).get("engagement")
        comparison.append({"platform": PLATFORM_NAMES.get(plat, plat),
                           "posts": (cur.get(plat) or {}).get("posts", 0), "posts_before": (prev.get(plat) or {}).get("posts", 0),
                           "eng": c, "eng_before": p, "pct": pct(c, p)})
    measured = sorted((r for r in rows if r["snapshot"]), key=lambda r: r["engagement"], reverse=True)[:5]
    best = [{"label": f"{t['weekdays'][b['weekday']]} {b['hour']:02d}:00", **b} for b in best_times(rows, tz)]
    return {
        "t": t, "rtl": language == "ar", "lang": language, "tenant": tenant.name or tenant.external_id,
        "month_label": f"{t['months'][month.month - 1]} {month.year}",
        "total_posts": len(rows), "total_measured": sum(1 for r in rows if r["snapshot"]),
        "platforms": [{"name": PLATFORM_NAMES.get(k, k), **v} for k, v in sorted(totals.items())],
        "metric_keys": ["views", "likes", "comments", "shares"],
        "comparison": comparison, "top": measured, "best_times": best,
        "hashtags": hashtag_stats(current)[:8], "tz": tz_name,
        "generated": t["generated"].format(when=timezone.now().astimezone(tz).strftime("%Y-%m-%d %H:%M")),
    }


def render_pdf(context: dict) -> bytes:
    from weasyprint import HTML  # imported lazily: needs system Pango

    html = render_to_string("analytics/report.html", context)
    return HTML(string=html).write_pdf()


def create(tenant, month: date, language: str = "en", created_by: str = "") -> Report:
    language = language if language in T else "en"
    pdf = render_pdf(build_context(tenant, month, language))
    key, _url = storage.upload_private(
        f"{tenant.external_id}/reports/{month:%Y-%m}-{uuid.uuid4().hex}.pdf", io.BytesIO(pdf), "application/pdf")
    return Report.objects.create(tenant=tenant, month=month, language=language, storage_key=key,
                                 size_bytes=len(pdf), created_by=created_by)


__all__ = ["create", "build_context", "render_pdf", "previous_month", "engagement", "latest"]
