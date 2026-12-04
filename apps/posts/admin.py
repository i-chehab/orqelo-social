from django.contrib import admin

from .models import MediaAsset, Post, PostTarget, PublishAttempt


class PostTargetInline(admin.TabularInline):
    model = PostTarget
    extra = 0
    fields = ["account", "status", "publish_at", "attempts", "external_url", "last_error"]
    readonly_fields = fields


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = ["id", "tenant", "format", "scheduled_at", "created_at"]
    list_filter = ["format"]
    inlines = [PostTargetInline]


@admin.register(PostTarget)
class PostTargetAdmin(admin.ModelAdmin):
    list_display = ["id", "post", "account", "status", "publish_at", "attempts"]
    list_filter = ["status", "account__platform"]


admin.site.register(MediaAsset)
admin.site.register(PublishAttempt)
