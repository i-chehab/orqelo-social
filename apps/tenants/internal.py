"""Calls from Orqelo's backend about a whole tenant (not on behalf of a user).

Auth: Authorization: Bearer <ORQELO_INTERNAL_KEY>, compared in constant time.
An empty ORQELO_INTERNAL_KEY disables these routes (503); they never pass open.

POST   /api/internal/tenants/{tid}/suspend/  add-on cancelled or tenant suspended:
       users are refused, nothing is published. Scheduled posts stay as they are.
POST   /api/internal/tenants/{tid}/resume/   back on. Posts whose time passed while
       suspended are marked failed ("missed"), so nothing goes out late by surprise.
POST   /api/internal/tenants/{tid}/export/   start a workspace export (zip of
       everything; e.g. a data request). 202 with its id, or the running one.
GET    /api/internal/tenants/{tid}/export/{id}/   status; when ready, a
       15-minute download_url.
DELETE /api/internal/tenants/{tid}/          tenant deleted in Orqelo: suspend now,
       then in the background revoke every connection, delete media files and
       delete all of the tenant's data. 202.
"""

import hmac

from django.conf import settings
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import permissions, serializers, status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.posts.models import PostTarget

from .models import Tenant

MISSED = "Missed: the add-on was off at the scheduled time. Reschedule it."


class InternalKey(permissions.BasePermission):
    message = "Invalid internal key."

    def has_permission(self, request, view):
        key = settings.ORQELO_INTERNAL_KEY
        if not key:
            return False
        header = request.headers.get("Authorization", "")
        sent = header[7:] if header.startswith("Bearer ") else ""
        return hmac.compare_digest(sent.encode(), key.encode())


class NotConfigured(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Internal API is not configured."


class _InternalView(APIView):
    authentication_classes = []
    permission_classes = [InternalKey]
    throttle_classes = []

    def initial(self, request, *args, **kwargs):
        if not settings.ORQELO_INTERNAL_KEY:
            raise NotConfigured()
        super().initial(request, *args, **kwargs)


Result = inline_serializer("TenantState", {
    "tenant_id": serializers.CharField(), "active": serializers.BooleanField(),
    "missed": serializers.IntegerField(required=False),
})


class SuspendTenant(_InternalView):
    @extend_schema(request=None, responses=Result)
    def post(self, request, tid: str):
        # Create it inactive if Orqelo suspends before the tenant's first visit.
        tenant, created = Tenant.objects.get_or_create(external_id=tid, defaults={"is_active": False})
        if not created:
            Tenant.objects.filter(id=tenant.id).update(is_active=False)
        return Response({"tenant_id": tid, "active": False})


class ResumeTenant(_InternalView):
    @extend_schema(request=None, responses=Result)
    def post(self, request, tid: str):
        tenant = Tenant.objects.filter(external_id=tid).first()
        if tenant is None:
            return Response({"tenant_id": tid, "active": True, "missed": 0})
        now = timezone.now()
        missed = PostTarget.objects.filter(
            post__tenant=tenant, status=PostTarget.Status.SCHEDULED, publish_at__lt=now,
        ).update(status=PostTarget.Status.FAILED, last_error=MISSED, updated_at=now)
        Tenant.objects.filter(id=tenant.id).update(is_active=True)
        return Response({"tenant_id": tid, "active": True, "missed": missed})


class DeleteTenant(_InternalView):
    @extend_schema(request=None, responses={202: Result})
    def delete(self, request, tid: str):
        from .tasks import delete_tenant

        tenant = Tenant.objects.filter(external_id=tid).first()
        if tenant is not None:
            Tenant.objects.filter(id=tenant.id).update(is_active=False)
            delete_tenant.delay(tenant.id)
        return Response({"tenant_id": tid, "active": False}, status=status.HTTP_202_ACCEPTED)


ExportState = inline_serializer("InternalExport", {
    "id": serializers.IntegerField(), "status": serializers.CharField(),
    "size_bytes": serializers.IntegerField(), "expires_at": serializers.DateTimeField(allow_null=True),
    "download_url": serializers.URLField(allow_null=True),
})


def _export_state(export) -> dict:
    from apps.posts import storage

    url = None
    if export.status == "ready":
        url = storage.presigned_get(export.storage_key, f"social-studio-export-{export.created_at:%Y-%m-%d}.zip")
    return {"id": export.id, "status": export.status, "size_bytes": export.size_bytes,
            "expires_at": export.expires_at, "download_url": url}


class TenantExport(_InternalView):
    @extend_schema(request=inline_serializer("InternalExportStart", {
        "include_media": serializers.BooleanField(required=False, default=True)}), responses=ExportState)
    def post(self, request, tid: str):
        from apps.exports.api import start

        tenant = Tenant.objects.filter(external_id=tid).first()
        if tenant is None:
            return Response({"detail": "Unknown tenant."}, status=404)
        include = request.data.get("include_media", True) if isinstance(request.data, dict) else True
        export, created = start(tenant, "orqelo", bool(include))
        if created:
            from apps.audit.log import A, record
            record(tenant, A.EXPORT_STARTED, actor="orqelo", actor_name="Orqelo", include_media=bool(include),
                   source="internal")
        return Response(_export_state(export), status=202)


class TenantExportStatus(_InternalView):
    @extend_schema(request=None, responses=ExportState)
    def get(self, request, tid: str, pk: int):
        from apps.exports.models import WorkspaceExport

        export = WorkspaceExport.objects.filter(tenant__external_id=tid, pk=pk).first()
        if export is None:
            return Response({"detail": "Not found."}, status=404)
        return Response(_export_state(export))
