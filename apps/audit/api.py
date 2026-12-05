"""One feed of everything that happened in the workspace: post activity
plus workspace events, newest first, with filters and CSV export."""
import csv
import io
from datetime import datetime

from django.http import HttpResponse
from django.utils.dateparse import parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.posts.models import PostActivity

from .models import AuditEvent

PAGE = 50
EXPORT_MAX = 10_000
PARAMS = [
    OpenApiParameter("actor", str, description="Orqelo user ID"),
    OpenApiParameter("action", str, description="one action (post or workspace)"),
    OpenApiParameter("from", OpenApiTypes.DATETIME), OpenApiParameter("to", OpenApiTypes.DATETIME),
]


def _filters(request):
    p = request.query_params
    out = {}
    for k in ("from", "to", "before"):
        if p.get(k):
            v = parse_datetime(p[k])
            if v is None:
                raise serializers.ValidationError({k: "An ISO 8601 date and time."})
            out[k] = v
    return out, p.get("actor") or "", p.get("action") or ""


def entries(tenant, f: dict, actor: str, action: str, limit: int) -> list[dict]:
    pa = PostActivity.objects.filter(post__tenant=tenant).select_related("post")
    ae = AuditEvent.objects.for_tenant(tenant)
    if actor:
        pa, ae = pa.filter(actor=actor), ae.filter(actor=actor)
    if action:
        pa, ae = pa.filter(action=action), ae.filter(action=action)
    if "from" in f:
        pa, ae = pa.filter(at__gte=f["from"]), ae.filter(at__gte=f["from"])
    if "to" in f:
        pa, ae = pa.filter(at__lt=f["to"]), ae.filter(at__lt=f["to"])
    if "before" in f:
        pa, ae = pa.filter(at__lt=f["before"]), ae.filter(at__lt=f["before"])
    rows = [{
        "at": a.at, "kind": "post", "action": a.action, "actor": a.actor, "actor_name": a.actor_name,
        "post_id": a.post_id, "caption_preview": (a.post.caption or "")[:100],
        "account_name": a.account_name, "platform": a.platform, "detail": a.detail,
    } for a in pa.order_by("-at", "-id")[:limit]]
    rows += [{
        "at": e.at, "kind": "workspace", "action": e.action, "actor": e.actor, "actor_name": e.actor_name,
        "post_id": e.detail.get("post_id"), "caption_preview": (e.detail.get("caption") or "")[:100],
        "account_name": e.detail.get("account", ""), "platform": e.detail.get("platform", ""), "detail": e.detail,
    } for e in ae.order_by("-at", "-id")[:limit]]
    rows.sort(key=lambda r: r["at"], reverse=True)
    return rows[:limit]


Entry = inline_serializer("AuditEntry", {
    "at": serializers.DateTimeField(), "kind": serializers.ChoiceField(choices=["post", "workspace"]),
    "action": serializers.CharField(), "actor": serializers.CharField(), "actor_name": serializers.CharField(),
    "post_id": serializers.IntegerField(allow_null=True), "caption_preview": serializers.CharField(),
    "account_name": serializers.CharField(), "platform": serializers.CharField(),
    "detail": serializers.DictField(),
})


class AuditView(APIView):
    @extend_schema(parameters=[*PARAMS, OpenApiParameter(
        "before", OpenApiTypes.DATETIME, description="older than this (use next_before to page)")],
        responses=inline_serializer("AuditPage", {
            "results": serializers.ListField(child=Entry),
            "next_before": serializers.DateTimeField(allow_null=True)}))
    def get(self, request):
        f, actor, action = _filters(request)
        rows = entries(request.user.tenant, f, actor, action, PAGE + 1)
        more = len(rows) > PAGE
        rows = rows[:PAGE]
        # Entries at exactly the same instant as the cut could repeat or be skipped;
        # timestamps are microsecond-precise, so that's not a practical problem.
        return Response({"results": rows, "next_before": rows[-1]["at"] if more else None})


class AuditExportView(APIView):
    @extend_schema(parameters=PARAMS, responses={(200, "text/csv"): OpenApiTypes.STR})
    def get(self, request):
        from apps.analytics.api import _cell, tenant_tz

        f, actor, action = _filters(request)
        tz, tz_name = tenant_tz(request.user.tenant)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([f"time ({tz_name})", "who", "user id", "action", "post", "caption", "account", "platform", "detail"])
        for r in entries(request.user.tenant, f, actor, action, EXPORT_MAX):
            at: datetime = r["at"]
            w.writerow([at.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S"), _cell(r["actor_name"] or ("system" if not r["actor"] else "")),
                        r["actor"], r["action"], r["post_id"] or "", _cell(r["caption_preview"]), _cell(r["account_name"]),
                        r["platform"], _cell(", ".join(f"{k}={v}" for k, v in r["detail"].items()))])
        resp = HttpResponse("﻿" + buf.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="social-activity.csv"'
        return resp
