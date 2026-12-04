from django.db import models

from apps.posts.models import PostTarget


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
