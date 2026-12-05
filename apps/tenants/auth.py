"""Authenticate requests: JWTs issued by Orqelo (embedded use) or by Social
Studio itself (people who signed up directly; see apps/identity).

The token's issuer decides which is checked. Orqelo tokens:

Expected claims:
    sub  - Orqelo user ID (string, per RFC 7519)
    tid  - Orqelo tenant ID (Orqelo uses integers; strings also accepted)
    name - tenant display name (optional)
    user_name - the user's display name (optional; shown in post activity)
    tz - the business's IANA time zone, e.g. "Asia/Beirut" (optional; the
         calendar, composer, queue and CSV import use it)
    perms - the user's social_studio:* permissions (optional), e.g.
            ["social_studio:read", "social_studio:write", "social_studio:approve"].
            Absent = unknown: everyone counts as an approver and approval
            can't be required.
    limits - plan limits (optional), e.g. {"accounts": 5, "posts_per_month": 300,
             "ai_captions_per_month": 100}; a missing key means unlimited
    iss, aud, exp - standard
"""

from dataclasses import dataclass

import jwt
from django.conf import settings
from rest_framework import authentication, exceptions, permissions

from .models import Tenant


def valid_timezone(name: str) -> bool:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if not name or len(name) > 64:
        return False
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


@dataclass
class OrqeloPrincipal:
    """The person making a request, from either kind of token."""

    user_id: str
    tenant: Tenant
    user_name: str = ""
    perms: frozenset[str] | None = None  # None = Orqelo didn't say
    kind: str = "orqelo"                 # "orqelo" or "studio"
    role: str = ""                       # studio: owner / admin / editor / viewer
    user: object = None                  # studio: the identity.User

    def has(self, perm: str) -> bool:
        """Checked for studio users; Orqelo enforces its own permissions."""
        return self.kind != "studio" or f"social_studio:{perm}" in (self.perms or ())

    APPROVE = "social_studio:approve"

    @property
    def can_approve(self) -> bool:
        return self.perms is None or self.APPROVE in self.perms

    @property
    def approval_enforced(self) -> bool:
        """Posts by this user must wait for an approver."""
        return self.tenant.require_approval and not self.can_approve

    is_authenticated = True
    is_anonymous = False


class OrqeloJWTAuthentication(authentication.BaseAuthentication):
    keyword = "Bearer"

    def authenticate(self, request):
        header = authentication.get_authorization_header(request).decode()
        if not header:
            return None
        parts = header.split()
        if len(parts) != 2 or parts[0] != self.keyword:
            raise exceptions.AuthenticationFailed("Invalid Authorization header.")
        try:
            iss = jwt.decode(parts[1], options={"verify_signature": False}).get("iss")
        except jwt.PyJWTError as exc:
            raise exceptions.AuthenticationFailed(f"Invalid token: {exc}") from exc
        from apps.identity.tokens import ISSUER as STUDIO_ISSUER
        if iss == STUDIO_ISSUER:
            return self._studio(parts[1])
        return self._orqelo(parts[1])

    def _studio(self, token: str):
        from apps.identity.models import ROLE_PERMS, Membership, User
        from apps.identity.tokens import decode_access

        try:
            claims = decode_access(token)
        except jwt.PyJWTError as exc:
            raise exceptions.AuthenticationFailed(f"Invalid token: {exc}") from exc
        user = User.objects.filter(id=claims["sub"], is_active=True).first()
        if user is None or user.token_version != claims["tv"]:
            raise exceptions.AuthenticationFailed("Signed out. Sign in again.")
        m = (Membership.objects.select_related("tenant")
             .filter(user=user, tenant__external_id=claims.get("tid")).first())
        if m is None:
            raise exceptions.AuthenticationFailed("You're not a member of this workspace any more.")
        if not m.tenant.is_active:
            raise exceptions.AuthenticationFailed("Tenant is disabled.")
        if m.tenant.plan_status == "trial":
            from apps.billing.logic import end_trial_if_due
            end_trial_if_due(m.tenant)
        return OrqeloPrincipal(
            user_id=str(user.id), tenant=m.tenant, user_name=user.display_name[:150],
            perms=frozenset(f"social_studio:{p}" for p in ROLE_PERMS[m.role]),
            kind="studio", role=m.role, user=user,
        ), claims

    def _orqelo(self, token: str):
        cfg = settings.ORQELO_JWT
        if not cfg["KEY"]:
            raise exceptions.AuthenticationFailed("Orqelo sign-in isn't set up on this server.")
        try:
            claims = jwt.decode(
                token,
                cfg["KEY"],
                algorithms=[cfg["ALGORITHM"]],
                issuer=cfg["ISSUER"],
                audience=cfg["AUDIENCE"],
                leeway=cfg["LEEWAY"],
                options={"require": ["exp", "sub", "tid", "iss", "aud"]},
            )
        except jwt.PyJWTError as exc:
            raise exceptions.AuthenticationFailed(f"Invalid token: {exc}") from exc

        tenant, created = Tenant.objects.get_or_create(
            external_id=str(claims["tid"]),
            defaults={"name": claims.get("name", "")},
        )
        if not tenant.is_active:
            raise exceptions.AuthenticationFailed("Tenant is disabled.")
        changed = []
        limits = claims.get("limits")
        if isinstance(limits, dict) and limits != tenant.limits:
            tenant.limits = limits
            changed.append("limits")
        tz = claims.get("tz")
        if isinstance(tz, str) and tz != tenant.timezone and valid_timezone(tz):
            tenant.timezone = tz
            changed.append("timezone")
        if changed:
            tenant.save(update_fields=changed)
        user_name = claims.get("user_name")
        perms = claims.get("perms")
        return OrqeloPrincipal(
            user_id=str(claims["sub"]), tenant=tenant,
            user_name=user_name[:150] if isinstance(user_name, str) else "",
            perms=frozenset(p for p in perms if isinstance(p, str)) if isinstance(perms, list) else None,
        ), claims

    def authenticate_header(self, request):
        return self.keyword


class IsTenantMember(permissions.BasePermission):
    message = "Your role can only view this workspace."

    def has_permission(self, request, view):
        user = request.user
        if not isinstance(user, OrqeloPrincipal):
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        # A studio workspace whose trial or plan ended is read-only, except
        # for sorting out the plan, the team, sign-in, exports and deleting.
        if (user.tenant.access_blocked and request.method != "DELETE"
                and not request.path.startswith(PLAN_FREE_PATHS)):
            raise PlanRequired()
        # Viewers (studio) read only. Orqelo checks its own permissions.
        return user.has("write")


PLAN_FREE_PATHS = ("/api/v1/auth/", "/api/v1/team/", "/api/v1/billing/", "/api/v1/exports/")


class PlanRequired(exceptions.APIException):
    status_code = 402
    default_detail = "Your trial or plan has ended. Choose a plan to keep posting."
    default_code = "plan_required"


def require(user, perm: str) -> None:
    """403 unless a studio user's role has `perm` (accounts, team, ...)."""
    if isinstance(user, OrqeloPrincipal) and not user.has(perm):
        raise exceptions.PermissionDenied("Your role can't do this. Ask the workspace owner or an admin.")
