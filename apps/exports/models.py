from django.db import models

from apps.tenants.models import Tenant, TenantScopedQuerySet


class WorkspaceExport(models.Model):
    """A zip of everything in a workspace, built by a worker straight into
    object storage (never on the server's disk), downloadable for a week."""

    class Status(models.TextChoices):
        PENDING = "pending"
        RUNNING = "running"
        READY = "ready"
        FAILED = "failed"
        EXPIRED = "expired"

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="exports")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    include_media = models.BooleanField(default=True)
    storage_key = models.CharField(max_length=300, blank=True)
    size_bytes = models.BigIntegerField(default=0)
    error = models.CharField(max_length=500, blank=True)
    requested_by = models.CharField(max_length=64, blank=True)  # Orqelo user ID; "orqelo" = internal API
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    objects = TenantScopedQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
