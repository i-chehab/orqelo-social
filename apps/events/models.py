import uuid

from django.db import models

from apps.tenants.models import Tenant


class WebhookEvent(models.Model):
    """Outbox row for one event sent to Orqelo. Written in the same transaction
    as the change it describes, then delivered by a Celery task with retries."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="webhook_events")
    type = models.CharField(max_length=60)
    data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    delivered_at = models.DateTimeField(null=True, blank=True, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.TextField(blank=True)

    class Meta:
        ordering = ["created_at"]

    def payload(self) -> dict:
        return {
            "id": str(self.id),
            "type": self.type,
            "created_at": self.created_at.isoformat(),
            # Orqelo tenant IDs are integers; send them as JSON numbers.
            "tenant_id": int(self.tenant.external_id) if self.tenant.external_id.isdigit()
            else self.tenant.external_id,
            "data": self.data,
        }
