from django.contrib import admin

from .models import Tenant


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    list_display = ["id", "external_id", "name", "source", "plan", "plan_status", "trial_ends_at", "paid_until",
                    "is_active", "created_at"]
    list_filter = ["source", "plan_status", "is_active"]
    search_fields = ["external_id", "name"]
