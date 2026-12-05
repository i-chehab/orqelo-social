"""Plans for workspaces that signed up directly. Filled in by the plans task;
for now a trial starts with every new workspace."""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone


def start_trial(tenant) -> None:
    tenant.trial_ends_at = timezone.now() + timedelta(days=settings.STUDIO_TRIAL_DAYS)
    tenant.save(update_fields=["trial_ends_at"])
