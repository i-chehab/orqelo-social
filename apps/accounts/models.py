from django.db import models

from apps.tenants.models import Tenant, TenantScopedQuerySet

from .crypto import EncryptedTextField


class Platform(models.TextChoices):
    INSTAGRAM = "instagram", "Instagram"
    FACEBOOK = "facebook", "Facebook Page"
    LINKEDIN = "linkedin", "LinkedIn"
    YOUTUBE = "youtube", "YouTube"
    TIKTOK = "tiktok", "TikTok"
    X = "x", "X"


class SocialAccount(models.Model):
    """A connected profile/page/channel. Tokens are encrypted at rest."""

    class Status(models.TextChoices):
        ACTIVE = "active"
        NEEDS_REAUTH = "needs_reauth"
        DISABLED = "disabled"

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="social_accounts")
    platform = models.CharField(max_length=20, choices=Platform.choices)
    external_id = models.CharField(max_length=128)  # IG user ID, Page ID, URN, channel ID...
    display_name = models.CharField(max_length=200, blank=True)
    access_token = EncryptedTextField()
    refresh_token = EncryptedTextField(blank=True, default="")
    # A second credential some platforms need for specific calls. Facebook:
    # the long-lived *user* token, required by the Resumable Upload API for
    # feed videos (Page tokens can't start upload sessions). Expiry in
    # extra["secondary_expires_at"].
    secondary_token = EncryptedTextField(blank=True, default="")
    token_expires_at = models.DateTimeField(null=True, blank=True)
    scopes = models.JSONField(default=list, blank=True)
    extra = models.JSONField(default=dict, blank=True)  # platform-specific (e.g. linked page_id)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantScopedQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "platform", "external_id"], name="uniq_account_per_tenant"
            )
        ]

    def __str__(self):
        return f"{self.get_platform_display()}: {self.display_name or self.external_id}"


class DataDeletionRequest(models.Model):
    """A platform's request to delete one person's data (Meta's data-deletion
    callback). The person is stored only as a hash."""

    code = models.CharField(max_length=32, unique=True)  # confirmation code shown to the person
    platform = models.CharField(max_length=20)
    user_hash = models.CharField(max_length=64)  # sha256 of the platform's user ID
    accounts_deleted = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
