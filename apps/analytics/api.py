import csv
import io
import re
import zoneinfo
from collections import defaultdict
from datetime import date, timedelta

from django.http import HttpResponse, StreamingHttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.posts.models import PostTarget

from .fetchers import get_fetcher

METRIC_KEYS = ["views", "reach", "likes", "comments", "shares", "saved"]


def latest(target) -> tuple[str | None, dict]:
    """Prefer the 7-day snapshot over the 1-day one."""
    snaps = {m.kind: m.metrics for m in target.metrics.all()}
    for kind in ("d7", "d1"):
        if kind in snaps:
            return kind, snaps[kind]
    return None, {}


def engagement(m: dict) -> int:
    return sum(m.get(k, 0) or 0 for k in ("likes", "comments", "shares", "saved"))


def first_day_summary(targets) -> dict[str, dict]:
    """Per platform: posts, how many have first-day numbers, and the average
    first-day value per post of each metric reported. Comparing periods on the
    1-day snapshot only keeps it fair: recent posts don't have 7-day numbers
    yet, so totals would always make the latest period look worse."""
    out: dict[str, dict] = {}
    sums: dict[str, dict[str, list[int]]] = {}
    for t in targets:
        plat = t.account.platform
        agg = out.setdefault(plat, {"posts": 0, "measured": 0})
        agg["posts"] += 1
        d1 = next((m.metrics for m in t.metrics.all() if m.kind == "d1"), None)
        if d1 is None:
            continue
        agg["measured"] += 1
        s = sums.setdefault(plat, {})
        for k in METRIC_KEYS:
            if d1.get(k) is not None:
                s.setdefault(k, []).append(d1[k])
        s.setdefault("engagement", []).append(engagement(d1))
    for plat, s in sums.items():
        out[plat]["avg"] = {k: round(sum(v) / len(v), 1) for k, v in s.items() if v}
    return out


TOP_PER_PLATFORM = 3


# Best times: only suggest slots backed by the tenant's own measured posts.
BEST_MIN_POSTS = 8        # measured posts in the range before we say anything
BEST_MIN_PER_SLOT = 2     # a slot needs at least this many posts to be ranked
BEST_TOP = 3


def window(request: Request):
    p = request.query_params
    now = timezone.now()
    start = parse_datetime(p["from"]) if p.get("from") else now - timedelta(days=30)
    end = parse_datetime(p["to"]) if p.get("to") else now
    if start is None or end is None:
        raise serializers.ValidationError("Use ISO 8601 datetimes for from/to.")
    return start, end


def published_targets(request: Request, start, end):
    return published_targets_for(request.user.tenant, start, end)


def published_targets_for(tenant, start, end):
    return (
        PostTarget.objects.select_related("account", "post")
        .prefetch_related("metrics")
        .filter(post__tenant=tenant, status=PostTarget.Status.PUBLISHED,
                published_at__gte=start, published_at__lt=end)
        .order_by("-published_at")
    )


def row_for(t) -> dict:
    kind, m = latest(t)
    plat = t.account.platform
    return {
        "target_id": t.id, "post_id": t.post_id, "platform": plat,
        "account_name": t.account.display_name, "format": t.post.format,
        "caption_preview": (t.raw_caption or "")[:120], "published_at": t.published_at,
        "external_url": t.external_url, "snapshot": kind, "metrics": m,
        "engagement": engagement(m), "collected": get_fetcher(plat) is not None,
    }


def tenant_tz(tenant) -> tuple[zoneinfo.ZoneInfo, str]:
    name = tenant.timezone or "UTC"
    try:
        return zoneinfo.ZoneInfo(name), name
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return zoneinfo.ZoneInfo("UTC"), "UTC"


def best_times(rows: list[dict], tz: zoneinfo.ZoneInfo) -> list[dict]:
    """Weekday/hour slots (in the business time zone) whose measured posts got
    the highest average engagement. Empty when there isn't enough data."""
    measured = [r for r in rows if r["snapshot"]]
    if len(measured) < BEST_MIN_POSTS:
        return []
    slots: dict[tuple[int, int], list[int]] = defaultdict(list)
    for r in measured:
        local = r["published_at"].astimezone(tz)
        slots[(local.weekday(), local.hour)].append(r["engagement"])
    ranked = sorted(
        ((k, v) for k, v in slots.items() if len(v) >= BEST_MIN_PER_SLOT),
        key=lambda kv: (sum(kv[1]) / len(kv[1]), len(kv[1])), reverse=True,
    )
    return [{"weekday": wd, "hour": h, "posts": len(v), "avg_engagement": round(sum(v) / len(v), 1)}
            for (wd, h), v in ranked[:BEST_TOP]]


class AnalyticsView(APIView):
    """Totals per platform, top posts and best posting times for posts
    published in [from, to)."""

    @extend_schema(parameters=[
        OpenApiParameter("from", OpenApiTypes.DATETIME, description="default: 30 days ago"),
        OpenApiParameter("to", OpenApiTypes.DATETIME, description="default: now"),
    ], responses=inline_serializer("Analytics", {
        "from": serializers.DateTimeField(), "to": serializers.DateTimeField(),
        "totals": serializers.DictField(child=serializers.DictField()),
        "posts": serializers.ListField(child=serializers.DictField()),
        "best_times": serializers.ListField(child=inline_serializer("BestTime", {
            "weekday": serializers.IntegerField(help_text="0 = Monday"),
            "hour": serializers.IntegerField(),
            "posts": serializers.IntegerField(),
            "avg_engagement": serializers.FloatField(),
        })),
        "best_times_basis": serializers.IntegerField(help_text="measured posts the suggestion is based on"),
        "timezone": serializers.CharField(),
        "comparison": inline_serializer("AnalyticsComparison", {
            "previous_from": serializers.DateTimeField(),
            "previous_to": serializers.DateTimeField(),
            "current": serializers.DictField(child=serializers.DictField(),
                                             help_text="per platform: posts, measured, avg (first-day, per post)"),
            "previous": serializers.DictField(child=serializers.DictField()),
        }),
        "top_by_platform": serializers.DictField(child=serializers.ListField(child=serializers.DictField()),
                                                 help_text=f"up to {TOP_PER_PLATFORM} best posts per platform"),
    }))
    def get(self, request):
        start, end = window(request)
        totals: dict[str, dict] = {}
        rows = []
        current = list(published_targets(request, start, end))
        prev_start = start - (end - start)
        previous = list(published_targets(request, prev_start, start))
        for t in current:
            r = row_for(t)
            plat, m = r["platform"], r["metrics"]
            # Only metrics a platform actually reported appear in its totals,
            # so "no data" (e.g. Facebook views) isn't shown as 0.
            agg = totals.setdefault(plat, {"posts": 0, "measured": 0, "collected": r["collected"]})
            agg["posts"] += 1
            if r["snapshot"]:
                agg["measured"] += 1
                for k in METRIC_KEYS:
                    if m.get(k) is not None:
                        agg[k] = agg.get(k, 0) + m[k]
            rows.append(r)
        tz, tz_name = tenant_tz(request.user.tenant)
        best = best_times(rows, tz)
        rows.sort(key=lambda r: (r["engagement"], r["metrics"].get("views", 0)), reverse=True)
        top: dict[str, list] = {}
        for r in rows:
            if r["snapshot"] and len(top.setdefault(r["platform"], [])) < TOP_PER_PLATFORM:
                top[r["platform"]].append(r)
        return Response({
            "from": start, "to": end, "totals": totals, "posts": rows[:50],
            "best_times": best, "best_times_basis": sum(1 for r in rows if r["snapshot"]),
            "timezone": tz_name,
            "comparison": {"previous_from": prev_start, "previous_to": start,
                           "current": first_day_summary(current), "previous": first_day_summary(previous)},
            "top_by_platform": {k: v for k, v in top.items() if v},
        })


HASHTAG_RE = re.compile(r"(?<![\w&])#(\w{2,60})")
HASHTAG_MIN_USES = 2
HASHTAG_TOP = 15


def hashtags_of(text: str) -> set[str]:
    return {h.lower() for h in HASHTAG_RE.findall(text or "")}


def hashtag_stats(targets) -> list[dict]:
    """Hashtags from measured posts, ranked by the average interactions of
    the posts that used them. Only tags used at least twice, so one lucky
    post doesn't decide it."""
    uses: dict[str, list[int]] = {}
    for t in targets:
        kind, m = latest(t)
        if not kind:
            continue
        e = engagement(m)
        for tag in hashtags_of(t.raw_caption):
            uses.setdefault(tag, []).append(e)
    ranked = [{"tag": tag, "posts": len(v), "avg_engagement": round(sum(v) / len(v), 1)}
              for tag, v in uses.items() if len(v) >= HASHTAG_MIN_USES]
    ranked.sort(key=lambda r: (r["avg_engagement"], r["posts"]), reverse=True)
    return ranked[:HASHTAG_TOP]


class HashtagsView(APIView):
    """Hashtags that went with your best-performing posts."""

    @extend_schema(parameters=[
        OpenApiParameter("platform", str, description="only posts on this platform"),
        OpenApiParameter("days", int, description="look back this many days (default 90, max 365)"),
    ], responses=inline_serializer("HashtagStats", {
        "hashtags": serializers.ListField(child=inline_serializer("HashtagStat", {
            "tag": serializers.CharField(help_text="without #"), "posts": serializers.IntegerField(),
            "avg_engagement": serializers.FloatField()})),
        "basis": serializers.IntegerField(help_text="measured posts looked at"),
    }))
    def get(self, request):
        try:
            days = min(max(int(request.query_params.get("days", 90)), 7), 365)
        except ValueError:
            days = 90
        end = timezone.now()
        qs = published_targets(request, end - timedelta(days=days), end)
        if request.query_params.get("platform"):
            qs = qs.filter(account__platform=request.query_params["platform"])
        targets = list(qs)
        return Response({"hashtags": hashtag_stats(targets), "basis": sum(1 for t in targets if latest(t)[0])})


def _cell(v) -> str:
    """Neutralise spreadsheet formulas in user text (CSV injection)."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


class AnalyticsExportView(APIView):
    """Every published post in [from, to) with its latest numbers, as CSV."""

    @extend_schema(parameters=[
        OpenApiParameter("from", OpenApiTypes.DATETIME, description="default: 30 days ago"),
        OpenApiParameter("to", OpenApiTypes.DATETIME, description="default: now"),
    ], responses={(200, "text/csv"): OpenApiTypes.STR})
    def get(self, request):
        start, end = window(request)
        tz, tz_name = tenant_tz(request.user.tenant)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([f"published_at ({tz_name})", "platform", "account", "format", "caption",
                    "url", "snapshot", *METRIC_KEYS, "engagement"])
        for t in published_targets(request, start, end):
            r = row_for(t)
            m = r["metrics"]
            w.writerow([
                r["published_at"].astimezone(tz).strftime("%Y-%m-%d %H:%M"), r["platform"],
                _cell(r["account_name"]), r["format"], _cell(t.raw_caption or ""), r["external_url"] or "",
                r["snapshot"] or "", *["" if m.get(k) is None else m[k] for k in METRIC_KEYS],
                r["engagement"] if r["snapshot"] else "",
            ])
        resp = HttpResponse("\ufeff" + buf.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = (
            f'attachment; filename="social-analytics-{start:%Y%m%d}-{end:%Y%m%d}.csv"')
        return resp


class ReportSerializer(serializers.ModelSerializer):
    class Meta:
        from .models import Report
        model = Report
        fields = ["id", "month", "language", "size_bytes", "created_by", "created_at"]


class ReportsView(APIView):
    """Monthly PDF reports (stored in object storage, downloaded through the API)."""

    @extend_schema(responses=ReportSerializer(many=True))
    def get(self, request):
        from .models import Report
        return Response(ReportSerializer(Report.objects.for_tenant(request.user.tenant)[:60], many=True).data)

    @extend_schema(request=inline_serializer("ReportCreate", {
        "month": serializers.CharField(help_text="YYYY-MM; a finished month or the current one so far"),
        "language": serializers.ChoiceField(choices=["en", "ar"], default="en"),
    }), responses={201: ReportSerializer})
    def post(self, request):
        from . import reports
        m = re.fullmatch(r"(\d{4})-(\d{2})", str(request.data.get("month") or ""))
        if not m or not 1 <= int(m.group(2)) <= 12:
            return Response({"month": ["YYYY-MM."]}, status=400)
        month = date(int(m.group(1)), int(m.group(2)), 1)
        if month > timezone.localdate().replace(day=1):
            return Response({"month": ["That month hasn't started."]}, status=400)
        language = request.data.get("language") if request.data.get("language") in ("en", "ar") else "en"
        report = reports.create(request.user.tenant, month, language, created_by=request.user.user_id)
        from apps.audit.log import A, record
        record(request.user.tenant, A.REPORT_CREATED, request.user, month=f"{month:%Y-%m}", language=language)
        return Response(ReportSerializer(report).data, status=201)


class ReportFileView(APIView):
    """GET: download the PDF. DELETE: remove it (and its file)."""

    def _get(self, request, pk):
        from .models import Report
        return Report.objects.for_tenant(request.user.tenant).filter(pk=pk).first()

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    def get(self, request, pk):
        from apps.posts import storage
        report = self._get(request, pk)
        if report is None:
            return Response({"detail": "Not found."}, status=404)
        body = storage.open_stream(report.storage_key)
        resp = StreamingHttpResponse(body.iter_chunks(64 * 1024), content_type="application/pdf")
        resp["Content-Disposition"] = f'attachment; filename="social-report-{report.month:%Y-%m}.pdf"'
        if report.size_bytes:
            resp["Content-Length"] = str(report.size_bytes)
        return resp

    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        from apps.posts import storage
        report = self._get(request, pk)
        if report is None:
            return Response({"detail": "Not found."}, status=404)
        try:
            storage.delete(report.storage_key)
        finally:
            report.delete()
        return Response(status=204)
