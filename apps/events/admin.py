from django.contrib import admin

from .models import WebhookEvent


@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    list_display = ["created_at", "tenant", "type", "attempts", "delivered_at"]
    list_filter = ["type", ("delivered_at", admin.EmptyFieldListFilter)]
    readonly_fields = ["id", "tenant", "type", "data", "created_at", "delivered_at", "attempts", "last_error"]
