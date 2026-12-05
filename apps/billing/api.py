"""Plans page for studio workspaces: /api/v1/billing/."""

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import exceptions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.log import A, record
from apps.identity.api import IsStudioUser
from apps.tenants.auth import require
from apps.tenants.limits import accounts_used

from .models import Plan, UpgradeRequest

PlanOut = inline_serializer("BillingPlan", {
    "code": serializers.CharField(), "name": serializers.CharField(), "name_ar": serializers.CharField(),
    "price_monthly": serializers.DecimalField(max_digits=8, decimal_places=2), "currency": serializers.CharField(),
    "limits": serializers.DictField(child=serializers.IntegerField()),
    "free": serializers.BooleanField(help_text="the free plan: no price, no end date"),
})


def plan_data(p: Plan | None) -> dict | None:
    if p is None:
        return None
    from .logic import is_free
    return {"code": p.code, "name": p.name, "name_ar": p.name_ar, "price_monthly": p.price_monthly,
            "currency": p.currency, "limits": p.limits, "free": is_free(p)}


class BillingView(APIView):
    permission_classes = [IsStudioUser]

    @extend_schema(responses=inline_serializer("Billing", {
        "status": serializers.CharField(), "plan": PlanOut, "trial_ends_at": serializers.DateTimeField(allow_null=True),
        "paid_until": serializers.DateTimeField(allow_null=True), "usage": serializers.DictField(),
        "plans": serializers.ListField(child=PlanOut), "contact": serializers.CharField(),
        "pending_request": serializers.CharField(allow_null=True, help_text="plan code asked for, not handled yet"),
    }))
    def get(self, request):
        from apps.identity.models import Membership
        from apps.tenants.limits import usage

        t = request.user.tenant
        if t.source != "studio":
            raise exceptions.NotFound("Billing for this workspace is handled in Orqelo.")
        u = usage(t)
        u["seats"] = {"used": Membership.objects.filter(tenant=t).count(), "limit": t.limit("seats")}
        pending = UpgradeRequest.objects.filter(tenant=t, handled_at__isnull=True).select_related("plan").first()
        status = "expired" if t.access_blocked else t.plan_status
        return Response({
            "status": status, "plan": plan_data(t.plan), "trial_ends_at": t.trial_ends_at, "paid_until": t.paid_until,
            "usage": u, "plans": [plan_data(p) for p in Plan.objects.filter(is_public=True)],
            "contact": settings.STUDIO_SALES_CONTACT, "pending_request": pending.plan.code if pending else None,
        })


class UpgradeRequestView(APIView):
    permission_classes = [IsStudioUser]

    @extend_schema(request=inline_serializer("UpgradeInput", {
        "plan": serializers.CharField(), "note": serializers.CharField(required=False, allow_blank=True)}),
        responses=inline_serializer("UpgradeOk", {"ok": serializers.BooleanField()}))
    def post(self, request):
        t = request.user.tenant
        if t.source != "studio":
            raise exceptions.NotFound()
        require(request.user, "team")
        plan = get_object_or_404(Plan, code=str(request.data.get("plan") or ""), is_public=True)
        from .logic import is_free
        if is_free(plan):
            raise exceptions.ValidationError({"plan": ["The free plan needs no request."]})
        user = request.user.user
        note = str(request.data.get("note") or "")[:500]
        with transaction.atomic():
            UpgradeRequest.objects.filter(tenant=t, handled_at__isnull=True).delete()  # the latest ask wins
            UpgradeRequest.objects.create(tenant=t, plan=plan, requested_by=str(user.id),
                                          requested_by_name=user.display_name, contact=user.email or user.phone or "",
                                          note=note)
        record(t, A.PLAN_REQUESTED, request.user, plan=plan.code)
        if settings.STUDIO_SALES_EMAIL:
            body = (f"Workspace: {t.name} ({t.external_id})\nPlan: {plan.name}\nBy: {user.display_name} "
                    f"<{user.email or user.phone}>\nNote: {note}\n\nSet it in the admin, or:\n"
                    f"python manage.py set_plan {t.external_id} {plan.code} --months 1\n")
            transaction.on_commit(lambda: send_mail(f"[{settings.STUDIO_APP_NAME}] Plan request: {plan.name}",
                                                    body, settings.DEFAULT_FROM_EMAIL, [settings.STUDIO_SALES_EMAIL],
                                                    fail_silently=True))
        return Response({"ok": True})
