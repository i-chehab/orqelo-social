from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.tenants.models import Tenant

from .models import Plan

S = Tenant.PlanStatus
GRACE = timedelta(days=3)


def trial_plan() -> Plan | None:
    return Plan.objects.filter(code=settings.STUDIO_TRIAL_PLAN).first()


def free_plan() -> Plan | None:
    code = settings.STUDIO_FREE_PLAN
    return Plan.objects.filter(code=code).first() if code else None


def is_free(plan: Plan | None) -> bool:
    return bool(plan) and plan.code == settings.STUDIO_FREE_PLAN


def apply_limits(tenant: Tenant, plan: Plan | None) -> None:
    tenant.limits = dict(plan.limits) if plan else {}


def start_trial(tenant: Tenant) -> None:
    plan = trial_plan()
    tenant.plan, tenant.plan_status = plan, S.TRIAL
    tenant.trial_ends_at = timezone.now() + timedelta(days=settings.STUDIO_TRIAL_DAYS)
    apply_limits(tenant, plan)
    tenant.save(update_fields=["plan", "plan_status", "trial_ends_at", "limits"])


def move_to_free(tenant: Tenant, reason: str) -> bool:
    """Trial over or plan unpaid: onto the free plan (no end date), or read-only
    when there's no free plan. reason: "trial" or "unpaid". Emails the owner.
    Returns True if it moved to the free plan."""
    from apps.events.webhooks import emit

    plan = free_plan()
    if plan is None:
        tenant.plan_status = S.EXPIRED
        tenant.save(update_fields=["plan_status"])
        if reason == "trial":
            emit(tenant, "plan.trial_ended", {})
        return False
    tenant.plan, tenant.plan_status, tenant.paid_until = plan, S.FREE, None
    apply_limits(tenant, plan)
    tenant.save(update_fields=["plan", "plan_status", "paid_until", "limits"])
    emit(tenant, "plan.moved_to_free", {"reason": reason, "limits": plan.limits})
    return True


def end_trial_if_due(tenant: Tenant, now=None) -> None:
    """Called on each studio sign-in check, so nobody waits for the hourly sweep."""
    now = now or timezone.now()
    if tenant.plan_status == S.TRIAL and tenant.trial_ends_at and tenant.trial_ends_at < now:
        with transaction.atomic():
            t = Tenant.objects.select_for_update().get(id=tenant.id)
            if t.plan_status == S.TRIAL and t.trial_ends_at and t.trial_ends_at < now:
                move_to_free(t, "trial")
        tenant.refresh_from_db(fields=["plan", "plan_status", "paid_until", "limits"])


@transaction.atomic
def set_plan(tenant: Tenant, plan: Plan, months: int = 1, until=None) -> Tenant:
    """Manual activation (or renewal): this plan, paid until `until` or now/paid_until + months.
    The free plan has no end date: picking it just moves the workspace there."""
    if is_free(plan):
        tenant.plan, tenant.plan_status, tenant.paid_until = plan, S.FREE, None
        apply_limits(tenant, plan)
        tenant.save(update_fields=["plan", "plan_status", "paid_until", "limits"])
        return tenant
    if until is None:
        base = tenant.paid_until if tenant.paid_until and tenant.paid_until > timezone.now() and tenant.plan_id == plan.id else timezone.now()
        until = base + timedelta(days=30 * months)
    tenant.plan, tenant.plan_status, tenant.paid_until = plan, S.ACTIVE, until
    apply_limits(tenant, plan)
    tenant.save(update_fields=["plan", "plan_status", "paid_until", "limits"])
    return tenant


def sweep(now=None) -> dict:
    """Hourly: end trials, move unpaid plans to past due, then to the free plan
    (or expired when there's none)."""
    now = now or timezone.now()
    from apps.events.webhooks import emit

    out = {"trial_ended": 0, "past_due": 0, "expired": 0, "moved_to_free": 0, "reminded": 0}
    # Reminder 3 days before the trial ends (once: the cache key lasts past the trial).
    from django.core.cache import cache
    for t in Tenant.objects.filter(plan_status=S.TRIAL, trial_ends_at__gt=now, trial_ends_at__lte=now + timedelta(days=3)):
        if cache.add(f"trial_reminder:{t.id}", 1, 5 * 86400):
            emit(t, "plan.trial_ending", {"days": max(1, (t.trial_ends_at - now).days + 1)})
            out["reminded"] += 1
    for t in Tenant.objects.filter(plan_status=S.TRIAL, trial_ends_at__lt=now):
        out["trial_ended"] += 1
        out["moved_to_free"] += move_to_free(t, "trial")
    out["past_due"] = Tenant.objects.filter(plan_status=S.ACTIVE, paid_until__lt=now).update(plan_status=S.PAST_DUE)
    for t in Tenant.objects.filter(plan_status=S.PAST_DUE, paid_until__lt=now - GRACE):
        out["expired"] += 1
        out["moved_to_free"] += move_to_free(t, "unpaid")
    return out
