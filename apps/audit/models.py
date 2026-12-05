from django.db import models

from apps.tenants.models import Tenant, TenantScopedQuerySet


class AuditEvent(models.Model):
    """Workspace events that aren't about one post (post events live in
    PostActivity and are merged into the same feed)."""

    class Action(models.TextChoices):
        ACCOUNT_CONNECTED = "account_connected"        # detail: platform, account
        ACCOUNT_DISCONNECTED = "account_disconnected"  # detail: platform, account
        POST_DELETED = "post_deleted"                  # detail: post_id, caption
        MEDIA_DELETED = "media_deleted"                # detail: name, kind
        SETTINGS_CHANGED = "settings_changed"          # detail: fields
        REPORT_CREATED = "report_created"              # detail: month
        EXPORT_STARTED = "export_started"              # detail: include_media, source?
        MEMBER_INVITED = "member_invited"              # detail: email, role
        MEMBER_JOINED = "member_joined"                # detail: name, role
        MEMBER_ROLE_CHANGED = "member_role_changed"    # detail: name, role, previous
        MEMBER_REMOVED = "member_removed"              # detail: name, left?
        OWNER_CHANGED = "owner_changed"                # detail: name
        PLAN_REQUESTED = "plan_requested"              # detail: plan
        PLAN_CHANGED = "plan_changed"                  # by staff; detail: plan?, status, paid_until?, trial_ends_at?

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="audit_events")
    action = models.CharField(max_length=30, choices=Action.choices)
    actor = models.CharField(max_length=64, blank=True)       # Orqelo user ID; "" = the system
    actor_name = models.CharField(max_length=150, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = TenantScopedQuerySet.as_manager()

    class Meta:
        ordering = ["-at", "-id"]
        indexes = [models.Index(fields=["tenant", "at"])]
