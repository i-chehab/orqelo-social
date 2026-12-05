"""Plans for workspaces that signed up directly. Filled in by the plans task;
for now a trial starts with every new workspace."""

from django.utils import timezone


def start_trial(tenant) -> None:
    from apps.billing.logic import start_trial as begin
    begin(tenant)


def check_seats(tenant, adding: int = 1, counting_invites: bool = True) -> None:
    """Raise if the plan's seat limit would be passed (members + pending invites)."""
    limit = tenant.limit("seats")
    if limit is None:
        return
    from rest_framework.exceptions import ValidationError

    from .models import Invitation, Membership
    used = Membership.objects.filter(tenant=tenant).count()
    if counting_invites:
        used += Invitation.objects.filter(tenant=tenant, accepted_at__isnull=True, revoked_at__isnull=True,
                                          expires_at__gt=timezone.now()).count()
    if used + adding > limit:
        raise ValidationError({"detail": f"Your plan allows {limit} people in this workspace.", "code": "seat_limit"})
