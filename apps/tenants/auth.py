"""Authenticate requests with JWTs issued by Orqelo.

Expected claims:
    sub  - Orqelo user ID (string, per RFC 7519)
    tid  - Orqelo tenant ID (Orqelo uses integers; strings also accepted)
    name - tenant display name (optional)
    user_name - the user's display name (optional; shown in post activity)
    limits - plan limits (optional), e.g. {"accounts": 5, "posts_per_month": 300,
             "ai_captions_per_month": 100}; a missing key means unlimited
    iss, aud, exp - standard
"""

from dataclasses import dataclass

import jwt
from django.conf import settings
from rest_framework import authentication, exceptions, permissions

from .models import Tenant


@dataclass
class OrqeloPrincipal:
    user_id: str
    tenant: Tenant
    user_name: str = ""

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

        cfg = settings.ORQELO_JWT
        try:
            claims = jwt.decode(
                parts[1],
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
        limits = claims.get("limits")
        if isinstance(limits, dict) and limits != tenant.limits:
            tenant.limits = limits
            tenant.save(update_fields=["limits"])
        user_name = claims.get("user_name")
        return OrqeloPrincipal(
            user_id=str(claims["sub"]), tenant=tenant,
            user_name=user_name[:150] if isinstance(user_name, str) else "",
        ), claims

    def authenticate_header(self, request):
        return self.keyword


class IsTenantMember(permissions.BasePermission):
    def has_permission(self, request, view):
        return isinstance(request.user, OrqeloPrincipal)
