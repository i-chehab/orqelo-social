"""People who sign in to Social Studio directly (not through Orqelo), and
which workspaces they belong to. A workspace is a Tenant (source=studio)."""

from django.contrib.auth.hashers import check_password, make_password
from django.db import models
from django.db.models.functions import Lower

from apps.tenants.models import Tenant


class User(models.Model):
    email = models.EmailField(max_length=254, null=True, blank=True)   # stored lowercase
    email_verified_at = models.DateTimeField(null=True, blank=True)
    phone = models.CharField(max_length=20, null=True, blank=True)     # E.164, e.g. +96171000000
    phone_verified_at = models.DateTimeField(null=True, blank=True)
    password = models.CharField(max_length=200, blank=True)            # "" = no password (Google, link, phone)
    google_sub = models.CharField(max_length=64, null=True, blank=True, unique=True)
    name = models.CharField(max_length=150, blank=True)
    locale = models.CharField(max_length=2, default="en")
    # Emails this person gets: {"problems": bool, "approvals": bool, "plan": bool}; missing = on.
    email_prefs = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    # Runs the product: sees every workspace in the staff pages (/staff).
    # Set with `manage.py make_staff <email>`; never from the API.
    is_staff = models.BooleanField(default=False)
    # Bumped to sign the person out everywhere (password reset, "sign out all").
    token_version = models.PositiveIntegerField(default=0)
    last_login_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("email"), name="identity_user_email_unique"),
            models.UniqueConstraint(fields=["phone"], name="identity_user_phone_unique"),
        ]

    def __str__(self):
        return self.email or self.phone or f"user {self.id}"

    def set_password(self, raw: str) -> None:
        self.password = make_password(raw)

    def check_password(self, raw: str) -> bool:
        return bool(self.password) and check_password(raw, self.password)

    @property
    def display_name(self) -> str:
        return self.name or (self.email or "").split("@")[0] or self.phone or ""


class Membership(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner"     # everything, incl. team and plan
        ADMIN = "admin"     # everything but removing the owner
        EDITOR = "editor"   # write and schedule (needs approval when it's on)
        VIEWER = "viewer"   # read only

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.EDITOR)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "tenant"], name="one_membership")]
        ordering = ["created_at"]


class RefreshToken(models.Model):
    """A long-lived sign-in, kept as an httpOnly cookie. Rotated on every use;
    reusing an old one revokes its whole family (stolen-token detection)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="refresh_tokens")
    token_hash = models.CharField(max_length=64, unique=True)
    family = models.CharField(max_length=32, db_index=True)
    tenant = models.ForeignKey(Tenant, null=True, blank=True, on_delete=models.SET_NULL)  # last workspace
    user_agent = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)


class OneTimeCode(models.Model):
    """Email links (verify, reset, magic link), phone codes and Google hand-offs.
    Only a hash is stored."""

    class Purpose(models.TextChoices):
        VERIFY_EMAIL = "verify_email"
        RESET_PASSWORD = "reset_password"
        MAGIC_LINK = "magic_link"
        PHONE = "phone"            # sign in / sign up with a phone code
        LOGIN_HANDOFF = "handoff"  # Google callback -> SPA, single use

    purpose = models.CharField(max_length=15, choices=Purpose.choices)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE)
    target = models.CharField(max_length=254, db_index=True)   # email or phone it was sent to
    code_hash = models.CharField(max_length=64, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)


Role = Membership.Role
ROLE_PERMS = {
    Role.OWNER: {"read", "write", "approve", "accounts", "team"},
    Role.ADMIN: {"read", "write", "approve", "accounts", "team"},
    Role.EDITOR: {"read", "write"},
    Role.VIEWER: {"read"},
}


class Invitation(models.Model):
    """An email invitation to join a workspace. The link holds a random
    token; only its hash is stored."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="invitations")
    email = models.EmailField(max_length=254)
    role = models.CharField(max_length=10, choices=Membership.Role.choices, default=Membership.Role.EDITOR)
    token_hash = models.CharField(max_length=64, unique=True)
    invited_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def pending(self) -> bool:
        from django.utils import timezone
        return not (self.accepted_at or self.revoked_at) and self.expires_at > timezone.now()
