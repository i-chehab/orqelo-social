"""Per-tenant rate limits. Every user in a tenant shares the tenant's budget."""

from rest_framework.throttling import SimpleRateThrottle


class TenantThrottle(SimpleRateThrottle):
    scope = "tenant"

    def get_cache_key(self, request, view):
        tenant = getattr(request.user, "tenant", None)
        if tenant is None:
            return None  # unauthenticated requests are rejected by auth anyway
        return self.cache_format % {"scope": self.scope, "ident": tenant.id}


class AIThrottle(TenantThrottle):
    scope = "ai"


class UploadThrottle(TenantThrottle):
    scope = "upload"


class ConnectThrottle(TenantThrottle):
    scope = "connect"
