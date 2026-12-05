from django.contrib import admin, messages
from django.utils import timezone

from .logic import set_plan
from .models import Plan, UpgradeRequest


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "price_monthly", "currency", "limits", "is_public", "sort"]


@admin.register(UpgradeRequest)
class UpgradeRequestAdmin(admin.ModelAdmin):
    list_display = ["created_at", "tenant", "plan", "requested_by_name", "contact", "handled_at"]
    list_filter = ["handled_at"]
    actions = ["activate_one_month"]

    @admin.action(description="Payment received: activate this plan for 1 month")
    def activate_one_month(self, request, queryset):
        for r in queryset.select_related("tenant", "plan"):
            set_plan(r.tenant, r.plan, months=1)
            r.handled_at = timezone.now()
            r.save(update_fields=["handled_at"])
        messages.success(request, f"Activated {queryset.count()}.")
