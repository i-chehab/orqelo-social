from django.db import models

from apps.posts.models import PostTarget
from apps.tenants.models import Tenant, TenantScopedQuerySet


class Comment(models.Model):
    """A comment on one of the workspace's published posts, copied from the
    platform by the sync task, or a reply we sent from the inbox."""

    class State(models.TextChoices):
        OPEN = "open"          # nobody here has dealt with it
        REPLIED = "replied"
        DONE = "done"          # marked as handled without replying

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="comments")
    target = models.ForeignKey(PostTarget, on_delete=models.CASCADE, related_name="comments")
    external_id = models.CharField(max_length=200)
    parent_external_id = models.CharField(max_length=200, blank=True)  # set on replies
    author_name = models.CharField(max_length=200, blank=True)
    text = models.TextField(blank=True)
    commented_at = models.DateTimeField(null=True, blank=True)
    from_us = models.BooleanField(default=False)  # written by the connected account
    state = models.CharField(max_length=10, choices=State.choices, default=State.OPEN, db_index=True)
    handled_by_name = models.CharField(max_length=150, blank=True)
    handled_at = models.DateTimeField(null=True, blank=True)
    fetched_at = models.DateTimeField(auto_now_add=True)

    objects = TenantScopedQuerySet.as_manager()

    class Meta:
        ordering = ["-commented_at", "-id"]
        constraints = [models.UniqueConstraint(fields=["target", "external_id"], name="uniq_comment_per_target")]
        indexes = [models.Index(fields=["tenant", "state", "commented_at"])]
