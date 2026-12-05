"""Staff pages: people who run Social Studio see every workspace, follow up on
plan requests, change plans and manage users. /api/v1/staff/...

Only studio users with User.is_staff (set with `manage.py make_staff`). Every
change to a workspace is written to that workspace's activity log as done by
the Social Studio team, and to the server log with the staff member's ID.
"""

import logging
import re
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import exceptions, permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import SocialAccount
from apps.audit.log import A, record
from apps.billing.logic import set_plan
from apps.billing.models import LIMIT_KEYS, Plan, UpgradeRequest
from apps.identity.models import Membership, RefreshToken, User
from apps.posts.models import PostTarget
from apps.tenants.auth import OrqeloPrincipal
from apps.tenants.internal import MISSED
from apps.tenants.limits import usage
from apps.tenants.models import Tenant

log = logging.getLogger(__name__)
S = Tenant.PlanStatus
TEAM = "Social Studio team"
PAGE = 50


class IsStaff(permissions.BasePermission):
    message = "Staff only."

    def has_permission(self, request, view):
        u = request.user
        return isinstance(u, OrqeloPrincipal) and u.kind == "studio" and bool(getattr(u.user, "is_staff", False))


class StaffView(APIView):
    permission_classes = [IsStaff]


def audit(request, tenant, **detail):
    record(tenant, A.PLAN_CHANGED, actor="staff", actor_name=TEAM, **detail)
    log.info("staff %s changed workspace %s: %s", request.user.user_id, tenant.external_id, detail)


def iso(dt):
    return dt.isoformat() if dt else None


# ------------------------------------------------------------------ shapes
def _shape(name: str, fields: dict):
    """One serializer class per shape (one schema component); a new instance per use."""
    cls = type(inline_serializer(name, fields))
    return lambda: cls()


PlanOut = _shape("StaffPlan", {
    "id": serializers.IntegerField(), "code": serializers.CharField(), "name": serializers.CharField(),
    "name_ar": serializers.CharField(), "price_monthly": serializers.DecimalField(max_digits=8, decimal_places=2),
    "currency": serializers.CharField(), "limits": serializers.DictField(child=serializers.IntegerField()),
    "is_public": serializers.BooleanField(), "sort": serializers.IntegerField(),
    "workspaces": serializers.IntegerField(),
})

WorkspaceOut = _shape("StaffWorkspace", {
    "id": serializers.CharField(), "name": serializers.CharField(),
    "source": serializers.ChoiceField(choices=Tenant.Source.choices),
    "active": serializers.BooleanField(), "status": serializers.CharField(),
    "blocked": serializers.BooleanField(), "plan": serializers.CharField(allow_null=True),
    "plan_name": serializers.CharField(allow_null=True),
    "trial_ends_at": serializers.DateTimeField(allow_null=True), "paid_until": serializers.DateTimeField(allow_null=True),
    "created_at": serializers.DateTimeField(), "owner": serializers.CharField(allow_null=True),
    "members": serializers.IntegerField(), "accounts": serializers.IntegerField(),
})

MemberOut = _shape("StaffMember", {
    "user": serializers.IntegerField(), "name": serializers.CharField(), "contact": serializers.CharField(),
    "role": serializers.CharField(), "active": serializers.BooleanField(),
})

RequestOut = _shape("StaffRequest", {
    "id": serializers.IntegerField(), "workspace": serializers.CharField(), "workspace_name": serializers.CharField(),
    "plan": serializers.CharField(), "plan_name": serializers.CharField(),
    "price_monthly": serializers.DecimalField(max_digits=8, decimal_places=2), "currency": serializers.CharField(),
    "by": serializers.CharField(), "contact": serializers.CharField(), "note": serializers.CharField(),
    "created_at": serializers.DateTimeField(), "handled_at": serializers.DateTimeField(allow_null=True),
})

UserOut = _shape("StaffUser", {
    "id": serializers.IntegerField(), "name": serializers.CharField(), "email": serializers.CharField(allow_null=True),
    "email_verified": serializers.BooleanField(), "phone": serializers.CharField(allow_null=True),
    "google": serializers.BooleanField(), "active": serializers.BooleanField(), "is_staff": serializers.BooleanField(),
    "created_at": serializers.DateTimeField(), "last_login_at": serializers.DateTimeField(allow_null=True),
    "workspaces": serializers.ListField(child=inline_serializer("StaffUserWorkspace", {
        "id": serializers.CharField(), "name": serializers.CharField(), "role": serializers.CharField()})),
})


def plan_out(p: Plan, count: int = 0) -> dict:
    return {"id": p.id, "code": p.code, "name": p.name, "name_ar": p.name_ar, "price_monthly": p.price_monthly,
            "currency": p.currency, "limits": p.limits, "is_public": p.is_public, "sort": p.sort,
            "workspaces": count}


def owner_of(t: Tenant) -> str | None:
    m = next((m for m in t.memberships.all() if m.role == Membership.Role.OWNER), None)
    return (m.user.email or m.user.phone) if m else None


def workspace_out(t: Tenant) -> dict:
    return {
        "id": t.external_id, "name": t.name, "source": t.source, "active": t.is_active,
        "status": t.plan_status, "blocked": t.access_blocked,
        "plan": t.plan.code if t.plan else None, "plan_name": t.plan.name if t.plan else None,
        "trial_ends_at": t.trial_ends_at, "paid_until": t.paid_until, "created_at": t.created_at,
        "owner": owner_of(t), "members": t.n_members, "accounts": t.n_accounts,
    }


def request_out(r: UpgradeRequest) -> dict:
    return {"id": r.id, "workspace": r.tenant.external_id, "workspace_name": r.tenant.name, "plan": r.plan.code,
            "plan_name": r.plan.name, "price_monthly": r.plan.price_monthly, "currency": r.plan.currency,
            "by": r.requested_by_name, "contact": r.contact, "note": r.note, "created_at": r.created_at,
            "handled_at": r.handled_at}


def user_out(u: User) -> dict:
    return {"id": u.id, "name": u.name, "email": u.email, "email_verified": bool(u.email_verified_at),
            "phone": u.phone, "google": bool(u.google_sub), "active": u.is_active, "is_staff": u.is_staff,
            "created_at": u.created_at, "last_login_at": u.last_login_at,
            "workspaces": [{"id": m.tenant.external_id, "name": m.tenant.name, "role": m.role}
                           for m in u.memberships.all()]}


def workspaces_qs():
    return (Tenant.objects.select_related("plan").prefetch_related("memberships__user")
            .annotate(n_members=Count("memberships", distinct=True),
                      n_accounts=Count("social_accounts", distinct=True)))


def get_workspace(wid: str) -> Tenant:
    return get_object_or_404(workspaces_qs(), external_id=wid)


def studio_only(t: Tenant) -> None:
    if t.source != Tenant.Source.STUDIO:
        raise exceptions.ValidationError({"detail": "This workspace's plan is managed in Orqelo."})


# ---------------------------------------------------------------- overview
class OverviewView(StaffView):
    @extend_schema(responses=inline_serializer("StaffOverview", {
        "workspaces": serializers.DictField(child=serializers.IntegerField(),
                                            help_text="studio workspaces by status, plus total and orqelo"),
        "signups": serializers.DictField(child=serializers.IntegerField(), help_text="last 7 and 30 days"),
        "users": serializers.IntegerField(),
        "monthly_revenue": serializers.DictField(
            child=serializers.DecimalField(max_digits=12, decimal_places=2),
            help_text="price of every active plan, by currency (what's paid, not collected)"),
        "open_requests": serializers.IntegerField(),
        "trials_ending": serializers.ListField(child=WorkspaceOut()),
        "renewals_due": serializers.ListField(child=WorkspaceOut()),
        "published_30d": serializers.IntegerField(), "failed_30d": serializers.IntegerField(),
    }))
    def get(self, request):
        now = timezone.now()
        studio = Tenant.objects.filter(source=Tenant.Source.STUDIO)
        by_status = {r["plan_status"]: r["n"] for r in studio.values("plan_status").annotate(n=Count("id"))}
        counts = {s: by_status.get(s, 0) for s in (S.TRIAL, S.FREE, S.ACTIVE, S.PAST_DUE, S.EXPIRED, S.CANCELED)}
        # A trial whose date passed but the sweep hasn't run yet: count it where it's going.
        late = studio.filter(plan_status=S.TRIAL, trial_ends_at__lt=now).count()
        counts[S.TRIAL] -= late
        counts[S.FREE if settings.STUDIO_FREE_PLAN else S.EXPIRED] += late
        counts["total"] = studio.count()
        counts["orqelo"] = Tenant.objects.filter(source=Tenant.Source.ORQELO).count()
        counts["suspended"] = studio.filter(is_active=False).count()

        revenue: dict[str, Decimal] = {}
        for price, cur in studio.filter(plan_status__in=[S.ACTIVE, S.PAST_DUE], plan__isnull=False,
                                        is_active=True).values_list("plan__price_monthly", "plan__currency"):
            revenue[cur] = revenue.get(cur, Decimal(0)) + price

        week = now + timedelta(days=7)
        trials = workspaces_qs().filter(source="studio", plan_status=S.TRIAL, trial_ends_at__gte=now,
                                        trial_ends_at__lte=week).order_by("trial_ends_at")[:20]
        renewals = workspaces_qs().filter(source="studio", plan_status__in=[S.ACTIVE, S.PAST_DUE],
                                          paid_until__lte=week).order_by("paid_until")[:20]
        month = now - timedelta(days=30)
        done = PostTarget.objects.filter(updated_at__gte=month)
        return Response({
            "workspaces": counts,
            "signups": {"7d": studio.filter(created_at__gte=now - timedelta(days=7)).count(),
                        "30d": studio.filter(created_at__gte=month).count()},
            "users": User.objects.count(),
            "monthly_revenue": revenue,
            "open_requests": UpgradeRequest.objects.filter(handled_at__isnull=True).count(),
            "trials_ending": [workspace_out(t) for t in trials],
            "renewals_due": [workspace_out(t) for t in renewals],
            "published_30d": PostTarget.objects.filter(published_at__gte=month).count(),
            "failed_30d": done.filter(status=PostTarget.Status.FAILED).count(),
        })


# -------------------------------------------------------------- workspaces
class WorkspacesView(StaffView):
    @extend_schema(responses=inline_serializer("StaffWorkspaces", {
        "results": serializers.ListField(child=WorkspaceOut()), "count": serializers.IntegerField(),
        "next": serializers.IntegerField(allow_null=True)}))
    def get(self, request):
        qs = workspaces_qs()
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(external_id__icontains=q)
                           | Q(memberships__user__email__icontains=q) | Q(memberships__user__phone__icontains=q))
        source = request.query_params.get("source")
        if source in Tenant.Source.values:
            qs = qs.filter(source=source)
        status = request.query_params.get("status")
        now = timezone.now()
        if status == "suspended":
            qs = qs.filter(is_active=False)
        elif status == S.TRIAL:
            qs = qs.filter(plan_status=S.TRIAL, trial_ends_at__gte=now)
        elif status == S.EXPIRED:
            qs = qs.filter(Q(plan_status=S.EXPIRED) | Q(plan_status=S.TRIAL, trial_ends_at__lt=now))
        elif status in (S.FREE, S.ACTIVE, S.PAST_DUE, S.CANCELED):
            qs = qs.filter(plan_status=status)
        qs = qs.distinct().order_by("-created_at")
        try:
            offset = max(0, int(request.query_params.get("offset") or 0))
        except ValueError:
            offset = 0
        count = qs.count()
        page = list(qs[offset:offset + PAGE])
        return Response({"results": [workspace_out(t) for t in page], "count": count,
                         "next": offset + PAGE if offset + PAGE < count else None})


class WorkspaceDetailView(StaffView):
    @extend_schema(operation_id="v1_staff_workspace_detail", responses=inline_serializer("StaffWorkspaceDetail", {
        "workspace": WorkspaceOut(), "limits": serializers.DictField(child=serializers.IntegerField()),
        "usage": serializers.DictField(), "members": serializers.ListField(child=MemberOut()),
        "requests": serializers.ListField(child=RequestOut()),
        "accounts_by_platform": serializers.DictField(child=serializers.IntegerField()),
        "published_30d": serializers.IntegerField(), "failed_30d": serializers.IntegerField(),
    }))
    def get(self, request, wid: str):
        t = get_workspace(wid)
        month = timezone.now() - timedelta(days=30)
        u = usage(t)
        u["seats"] = {"used": t.n_members, "limit": t.limit("seats")}
        targets = PostTarget.objects.filter(post__tenant=t)
        return Response({
            "workspace": workspace_out(t), "limits": t.limits or {}, "usage": u,
            "members": [{"user": m.user.id, "name": m.user.display_name, "contact": m.user.email or m.user.phone or "",
                         "role": m.role, "active": m.user.is_active} for m in t.memberships.all()],
            "requests": [request_out(r) for r in
                         UpgradeRequest.objects.filter(tenant=t).select_related("tenant", "plan")[:20]],
            "accounts_by_platform": {r["platform"]: r["n"] for r in
                                     SocialAccount.objects.filter(tenant=t).values("platform").annotate(n=Count("id"))},
            "published_30d": targets.filter(published_at__gte=month).count(),
            "failed_30d": targets.filter(status=PostTarget.Status.FAILED, updated_at__gte=month).count(),
        })


Changed = inline_serializer("StaffWorkspaceChanged", {"workspace": WorkspaceOut()})


class SetPlanView(StaffView):
    """Payment received (or a deal): this plan, for N months or until a date."""

    @extend_schema(request=inline_serializer("StaffSetPlan", {
        "plan": serializers.CharField(), "months": serializers.IntegerField(required=False, min_value=1, max_value=36),
        "until": serializers.DateTimeField(required=False, help_text="instead of months")}),
        responses=Changed)
    def post(self, request, wid: str):
        t = get_workspace(wid)
        studio_only(t)
        plan = get_object_or_404(Plan, code=str(request.data.get("plan") or ""))
        until = None
        if request.data.get("until"):
            until = parse_datetime(str(request.data["until"]))
            if until is None or until <= timezone.now():
                raise exceptions.ValidationError({"until": ["Pick a date in the future."]})
        try:
            raw = request.data.get("months")
            months = 1 if raw in (None, "") else int(raw)
        except (TypeError, ValueError):
            months = 0
        if not until and not 1 <= months <= 36:
            raise exceptions.ValidationError({"months": ["Between 1 and 36."]})
        with transaction.atomic():
            set_plan(t, plan, months=months, until=until)
            # Settles the workspace's open plan request.
            UpgradeRequest.objects.filter(tenant=t, handled_at__isnull=True).update(handled_at=timezone.now())
        audit(request, t, plan=plan.code, status=t.plan_status, paid_until=iso(t.paid_until))
        return Response({"workspace": workspace_out(get_workspace(wid))})


class ExtendTrialView(StaffView):
    @extend_schema(request=inline_serializer("StaffExtendTrial", {
        "days": serializers.IntegerField(min_value=1, max_value=90)}), responses=Changed)
    def post(self, request, wid: str):
        t = get_workspace(wid)
        studio_only(t)
        try:
            days = int(request.data.get("days") or 0)
        except (TypeError, ValueError):
            days = 0
        if not 1 <= days <= 90:
            raise exceptions.ValidationError({"days": ["Between 1 and 90."]})
        if t.plan_status not in (S.TRIAL, S.EXPIRED, S.FREE):
            raise exceptions.ValidationError({"detail": "Only a trial, or a workspace on the free plan or ended, can get trial days."})
        now = timezone.now()
        was = t.plan_status
        base = t.trial_ends_at if was == S.TRIAL and t.trial_ends_at and t.trial_ends_at > now else now
        t.trial_ends_at, t.plan_status = base + timedelta(days=days), S.TRIAL
        if t.plan is None or was in (S.FREE, S.EXPIRED):  # back on the trial plan's limits
            from apps.billing.logic import apply_limits, trial_plan
            t.plan = trial_plan()
            apply_limits(t, t.plan)
        t.save(update_fields=["trial_ends_at", "plan_status", "plan", "limits"])
        audit(request, t, status=S.TRIAL, trial_ends_at=iso(t.trial_ends_at))
        return Response({"workspace": workspace_out(get_workspace(wid))})


class CancelPlanView(StaffView):
    """The workspace stops paying: read-only now (they can still export)."""

    @extend_schema(request=None, responses=Changed)
    def post(self, request, wid: str):
        t = get_workspace(wid)
        studio_only(t)
        t.plan_status = S.CANCELED
        t.save(update_fields=["plan_status"])
        audit(request, t, status=S.CANCELED)
        return Response({"workspace": workspace_out(get_workspace(wid))})


class SuspendView(StaffView):
    """Abuse or a dispute: nobody can sign in to it and nothing publishes."""

    @extend_schema(request=None, responses=Changed)
    def post(self, request, wid: str):
        t = get_workspace(wid)
        if t.id == request.user.tenant.id or t.memberships.filter(user=request.user.user).exists():
            raise exceptions.ValidationError({"detail": "You can't suspend a workspace you belong to."})
        Tenant.objects.filter(id=t.id).update(is_active=False)
        log.info("staff %s suspended workspace %s", request.user.user_id, t.external_id)
        return Response({"workspace": workspace_out(get_workspace(wid))})


class ResumeView(StaffView):
    """Back on. Posts whose time passed meanwhile are marked missed, never sent late."""

    @extend_schema(request=None, responses=inline_serializer("StaffResumed", {
        "workspace": WorkspaceOut(), "missed": serializers.IntegerField()}))
    def post(self, request, wid: str):
        t = get_workspace(wid)
        now = timezone.now()
        missed = PostTarget.objects.filter(
            post__tenant=t, status=PostTarget.Status.SCHEDULED, publish_at__lt=now,
        ).update(status=PostTarget.Status.FAILED, last_error=MISSED, updated_at=now) if not t.is_active else 0
        Tenant.objects.filter(id=t.id).update(is_active=True)
        log.info("staff %s resumed workspace %s (%s missed)", request.user.user_id, t.external_id, missed)
        return Response({"workspace": workspace_out(get_workspace(wid)), "missed": missed})


# ---------------------------------------------------------- plan requests
class RequestsView(StaffView):
    @extend_schema(responses=inline_serializer("StaffRequests", {"results": serializers.ListField(child=RequestOut())}))
    def get(self, request):
        qs = UpgradeRequest.objects.select_related("tenant", "plan")
        if request.query_params.get("all") != "true":
            qs = qs.filter(handled_at__isnull=True)
        return Response({"results": [request_out(r) for r in qs[:200]]})


class DismissRequestView(StaffView):
    """Handled without changing the plan (they changed their mind, didn't pay...)."""

    @extend_schema(request=None, responses=inline_serializer("StaffRequestOut", {"request": RequestOut()}))
    def post(self, request, pk: int):
        r = get_object_or_404(UpgradeRequest.objects.select_related("tenant", "plan"), pk=pk)
        if r.handled_at is None:
            r.handled_at = timezone.now()
            r.save(update_fields=["handled_at"])
        return Response({"request": request_out(r)})


# ------------------------------------------------------------------- users
class UsersView(StaffView):
    @extend_schema(responses=inline_serializer("StaffUsers", {
        "results": serializers.ListField(child=UserOut()), "count": serializers.IntegerField(),
        "next": serializers.IntegerField(allow_null=True)}))
    def get(self, request):
        qs = User.objects.prefetch_related("memberships__tenant").order_by("-created_at")
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(email__icontains=q) | Q(phone__icontains=q) | Q(name__icontains=q))
        try:
            offset = max(0, int(request.query_params.get("offset") or 0))
        except ValueError:
            offset = 0
        count = qs.count()
        return Response({"results": [user_out(u) for u in qs[offset:offset + PAGE]], "count": count,
                         "next": offset + PAGE if offset + PAGE < count else None})


class UserActiveView(StaffView):
    """Block a person from signing in (signs them out everywhere), or let them back."""

    @extend_schema(request=inline_serializer("StaffUserActive", {"active": serializers.BooleanField()}),
                   responses=inline_serializer("StaffUserOut", {"user": UserOut()}))
    def post(self, request, pk: int):
        u = get_object_or_404(User.objects.prefetch_related("memberships__tenant"), pk=pk)
        active = request.data.get("active")
        if not isinstance(active, bool):
            raise exceptions.ValidationError({"active": ["true or false."]})
        if u.id == request.user.user.id:
            raise exceptions.ValidationError({"detail": "You can't block yourself."})
        if u.is_active != active:
            u.is_active = active
            fields = ["is_active"]
            if not active:
                u.token_version += 1
                fields.append("token_version")
                RefreshToken.objects.filter(user=u, revoked_at__isnull=True).update(revoked_at=timezone.now())
            u.save(update_fields=fields)
            log.info("staff %s set user %s active=%s", request.user.user_id, u.id, active)
        return Response({"user": user_out(u)})


# ------------------------------------------------------------------- plans
def plan_input(data, plan: Plan | None = None) -> dict:
    errors, out = {}, {}
    if plan is None:  # fixed once made: STUDIO_TRIAL_PLAN and requests refer to it
        code = str(data.get("code") or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,29}", code):
            errors["code"] = ["Lowercase letters, digits, - and _ (up to 30)."]
        elif Plan.objects.filter(code=code).exclude(id=getattr(plan, "id", None)).exists():
            errors["code"] = ["Another plan has this code."]
        out["code"] = code
    for f, n in (("name", 60), ("name_ar", 60)):
        if f in data or (plan is None and f == "name"):
            v = str(data.get(f) or "").strip()[:n]
            if f == "name" and not v:
                errors[f] = ["Required."]
            out[f] = v
    if "price_monthly" in data or plan is None:
        try:
            price = Decimal(str(data.get("price_monthly", "0")))
            if price < 0 or price >= Decimal("1000000"):
                raise ValueError
            out["price_monthly"] = price.quantize(Decimal("0.01"))
        except (ArithmeticError, ValueError):
            errors["price_monthly"] = ["A price, like 19 or 19.99."]
    if "currency" in data:
        cur = str(data.get("currency") or "").strip().upper()
        if len(cur) != 3 or not cur.isalpha():
            errors["currency"] = ["A 3-letter code, like USD."]
        out["currency"] = cur
    if "limits" in data:
        limits = data.get("limits")
        if not isinstance(limits, dict) or any(
                k not in LIMIT_KEYS or not isinstance(v, int) or isinstance(v, bool) or v < 0 for k, v in limits.items()):
            errors["limits"] = [f"Whole numbers for: {', '.join(LIMIT_KEYS)}. Leave one out for unlimited."]
        out["limits"] = limits
    for f in ("is_public",):
        if f in data:
            out[f] = bool(data[f])
    if "sort" in data:
        try:
            out["sort"] = max(0, min(999, int(data["sort"])))
        except (TypeError, ValueError):
            errors["sort"] = ["A number."]
    if errors:
        raise exceptions.ValidationError(errors)
    return out


PlanIn = inline_serializer("StaffPlanInput", {
    "code": serializers.CharField(required=False), "name": serializers.CharField(required=False),
    "name_ar": serializers.CharField(required=False, allow_blank=True),
    "price_monthly": serializers.DecimalField(max_digits=8, decimal_places=2, required=False),
    "currency": serializers.CharField(required=False),
    "limits": serializers.DictField(child=serializers.IntegerField(), required=False),
    "is_public": serializers.BooleanField(required=False), "sort": serializers.IntegerField(required=False),
})


PlanResult = inline_serializer("StaffPlanOut", {"plan": PlanOut()})


def plans_with_counts():
    counts = {r["plan"]: r["n"] for r in Tenant.objects.filter(plan__isnull=False).values("plan").annotate(n=Count("id"))}
    return [plan_out(p, counts.get(p.id, 0)) for p in Plan.objects.all()]


class PlansView(StaffView):
    @extend_schema(responses=inline_serializer("StaffPlans", {"results": serializers.ListField(child=PlanOut())}))
    def get(self, request):
        return Response({"results": plans_with_counts()})

    @extend_schema(request=PlanIn, responses={201: PlanResult})
    def post(self, request):
        p = Plan.objects.create(**plan_input(request.data))
        log.info("staff %s created plan %s", request.user.user_id, p.code)
        return Response({"plan": plan_out(p)}, status=201)


class PlanDetailView(StaffView):
    @extend_schema(request=PlanIn, responses=PlanResult)
    def patch(self, request, pk: int):
        p = get_object_or_404(Plan, pk=pk)
        data = plan_input(request.data, p)
        for k, v in data.items():
            setattr(p, k, v)
        with transaction.atomic():
            p.save()
            if "limits" in data:
                # Workspaces on this plan get the new limits now (studio only; Orqelo sends its own).
                Tenant.objects.filter(plan=p, source=Tenant.Source.STUDIO).update(limits=p.limits)
        log.info("staff %s changed plan %s: %s", request.user.user_id, p.code, sorted(data))
        n = Tenant.objects.filter(plan=p).count()
        return Response({"plan": plan_out(p, n)})
