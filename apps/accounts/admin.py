from django.contrib import admin

from .models import SocialAccount


@admin.register(SocialAccount)
class SocialAccountAdmin(admin.ModelAdmin):
    list_display = ["id", "tenant", "platform", "display_name", "status", "token_expires_at"]
    list_filter = ["platform", "status"]
    exclude = ["access_token", "refresh_token"]  # never show tokens in admin
