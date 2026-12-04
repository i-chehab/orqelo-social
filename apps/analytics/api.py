from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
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


class AnalyticsView(APIView):
    """Totals per platform and top posts for posts published in [from, to)."""

    @extend_schema(parameters=[
        OpenApiParameter("from", OpenApiTypes.DATETIME, description="default: 30 days ago"),
        OpenApiParameter("to", OpenApiTypes.DATETIME, description="default: now"),
    ], responses=inline_serializer("Analytics", {
        "from": serializers.DateTimeField(), "to": serializers.DateTimeField(),
        "totals": serializers.DictField(child=serializers.DictField()),
        "posts": serializers.ListField(child=serializers.DictField()),
    }))
    def get(self, request):
        p = request.query_params
        now = timezone.now()
        start = parse_datetime(p["from"]) if p.get("from") else now - timedelta(days=30)
        end = parse_datetime(p["to"]) if p.get("to") else now
        if start is None or end is None:
            raise serializers.ValidationError("Use ISO 8601 datetimes for from/to.")

        targets = (
            PostTarget.objects.select_related("account", "post")
            .prefetch_related("metrics")
            .filter(post__tenant=request.user.tenant, status=PostTarget.Status.PUBLISHED,
                    published_at__gte=start, published_at__lt=end)
        )
        totals: dict[str, dict] = {}
        rows = []
        for t in targets:
            kind, m = latest(t)
            plat = t.account.platform
            # Only metrics a platform actually reported appear in its totals,
            # so "no data" (e.g. Facebook views) isn't shown as 0.
            agg = totals.setdefault(plat, {"posts": 0, "measured": 0,
                                           "collected": get_fetcher(plat) is not None})
            agg["posts"] += 1
            if kind:
                agg["measured"] += 1
                for k in METRIC_KEYS:
                    if m.get(k) is not None:
                        agg[k] = agg.get(k, 0) + m[k]
            rows.append({
                "target_id": t.id, "post_id": t.post_id, "platform": plat,
                "account_name": t.account.display_name, "format": t.post.format,
                "caption_preview": (t.caption or "")[:120], "published_at": t.published_at,
                "external_url": t.external_url, "snapshot": kind, "metrics": m,
                "engagement": engagement(m), "collected": get_fetcher(plat) is not None,
            })
        rows.sort(key=lambda r: (r["engagement"], r["metrics"].get("views", 0)), reverse=True)
        return Response({"from": start, "to": end, "totals": totals, "posts": rows[:50]})
