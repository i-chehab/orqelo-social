from django.db import models

from apps.tenants.models import Tenant


class AIUsage(models.Model):
    """One successful AI request, for monthly limits and cost tracking."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="ai_usage")
    user_id = models.CharField(max_length=64)
    kind = models.CharField(max_length=30, default="captions")
    model = models.CharField(max_length=100)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
