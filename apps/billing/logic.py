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


def apply_limits(tenant: Tenant, plan: Plan | None) -> None:
    tenant.limits = dict(plan.limits) if plan else {}


def start_trial(tenant: Tenant) -> None:
    plan = trial_plan()
    tenant.plan, tenant.plan_status = plan, S.TRIAL
    tenant.trial_ends_at = timezone.now() + timedelta(days=settings.STUDIO_TRIAL_DAYS)
    apply_limits(tenant, plan)
    tenant.save(update_fields=["plan", "plan_status", "trial_ends_at", "limits"])


@transaction.atomic
def set_plan(tenant: Tenant, plan: Plan, months: int = 1, until=None) -> Tenant:
    """Manual activation (or renewal): this plan, paid until `until` or now/paid_until + months."""
    if until is None:
        base = tenant.paid_until if tenant.paid_until and tenant.paid_until > timezone.now() and tenant.plan_id == plan.id else timezone.now()
        until = base + timedelta(days=30 * months)
    tenant.plan, tenant.plan_status, tenant.paid_until = plan, S.ACTIVE, until
    apply_limits(tenant, plan)
    tenant.save(update_fields=["plan", "plan_status", "paid_until", "limits"])
    return tenant


def sweep(now=None) -> dict:
    """Daily: end trials, move unpaid plans to past due, then to expired."""
    now = now or timezone.now()
    from apps.events.webhooks import emit

    out = {"trial_ended": 0, "past_due": 0, "expired": 0, "reminded": 0}
    # Reminder 3 days before the trial ends (once: the cache key lasts past the trial).
    from django.core.cache import cache
    for t in Tenant.objects.filter(plan_status=S.TRIAL, trial_ends_at__gt=now, trial_ends_at__lte=now + timedelta(days=3)):
        if cache.add(f"trial_reminder:{t.id}", 1, 5 * 86400):
            emit(t, "plan.trial_ending", {"days": max(1, (t.trial_ends_at - now).days + 1)})
            out["reminded"] += 1
    ended = list(Tenant.objects.filter(plan_status=S.TRIAL, trial_ends_at__lt=now))
    out["trial_ended"] = Tenant.objects.filter(id__in=[t.id for t in ended]).update(plan_status=S.EXPIRED)
    for t in ended:
        emit(t, "plan.trial_ended", {})
    out["past_due"] = Tenant.objects.filter(plan_status=S.ACTIVE, paid_until__lt=now).update(plan_status=S.PAST_DUE)
    out["expired"] = Tenant.objects.filter(plan_status=S.PAST_DUE, paid_until__lt=now - GRACE).update(plan_status=S.EXPIRED)
    return out
