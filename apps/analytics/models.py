from django.db import models

from apps.posts.models import PostTarget
from apps.tenants.models import Tenant, TenantScopedQuerySet


class PostMetric(models.Model):
    """A snapshot of a published post's numbers, taken ~1 day and ~7 days after
    publishing. `metrics` keys are normalized across platforms:
    views, reach, likes, comments, shares, saved (missing = not provided)."""

    class Kind(models.TextChoices):
        DAY1 = "d1"
        DAY7 = "d7"

    target = models.ForeignKey(PostTarget, on_delete=models.CASCADE, related_name="metrics")
    kind = models.CharField(max_length=4, choices=Kind.choices)
    metrics = models.JSONField(default=dict)
    captured_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-captured_at"]
        constraints = [models.UniqueConstraint(fields=["target", "kind"], name="uniq_metric_kind")]


class Report(models.Model):
    """A monthly PDF report. The file lives in object storage (never on the
    server's disk) and is downloaded through the API, not a public URL."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="reports")
    month = models.DateField(help_text="first day of the month covered")
    language = models.CharField(max_length=2, default="en")
    storage_key = models.CharField(max_length=300)
    size_bytes = models.PositiveIntegerField(default=0)
    created_by = models.CharField(max_length=64, blank=True)  # "" = made automatically
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantScopedQuerySet.as_manager()

    class Meta:
        ordering = ["-month", "-created_at"]
