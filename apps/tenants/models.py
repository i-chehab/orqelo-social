from django.db import models


class Tenant(models.Model):
    """Mirror of an Orqelo tenant. Created on first authenticated request."""

    external_id = models.CharField(max_length=64, unique=True)  # Orqelo tenant ID
    name = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name or self.external_id


class TenantScopedQuerySet(models.QuerySet):
    def for_tenant(self, tenant):
        return self.filter(tenant=tenant)
