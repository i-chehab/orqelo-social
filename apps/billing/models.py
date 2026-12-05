"""Plans for workspaces that signed up here. Payment is manual for now:
an admin sets a workspace's plan and paid-until date (Django admin or
`manage.py set_plan`). Orqelo tenants don't use this; Orqelo sends limits."""

from django.db import models

from apps.tenants.models import Tenant

LIMIT_KEYS = ("accounts", "posts_per_month", "ai_captions_per_month", "seats")


class Plan(models.Model):
    code = models.SlugField(max_length=30, unique=True)
    name = models.CharField(max_length=60)
    name_ar = models.CharField(max_length=60, blank=True)
    price_monthly = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    currency = models.CharField(max_length=3, default="USD")
    # A missing key means unlimited. Keys: accounts, posts_per_month,
    # ai_captions_per_month, seats.
    limits = models.JSONField(default=dict, blank=True)
    is_public = models.BooleanField(default=True, help_text="shown on the plans page")
    sort = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort", "price_monthly"]

    def __str__(self):
        return f"{self.name} ({self.price_monthly} {self.currency}/mo)"


class UpgradeRequest(models.Model):
    """Someone asked for a plan from the app. An admin follows up and sets the plan."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="upgrade_requests")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT)
    requested_by = models.CharField(max_length=64)
    requested_by_name = models.CharField(max_length=150, blank=True)
    contact = models.CharField(max_length=254, blank=True)  # email or phone of the requester
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
