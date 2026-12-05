"""Workspace export: everything in the workspace as one zip.

POST /api/v1/exports/            start one (409 while another is running)
GET  /api/v1/exports/            recent exports
GET  /api/v1/exports/{id}/file/  {"url"}: a 15-minute download link
"""

from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.posts import storage

from .models import WorkspaceExport

S = WorkspaceExport.Status
ACTIVE = (S.PENDING, S.RUNNING)


class ExportSerializer(serializers.ModelSerializer):
    class Meta:
        model = WorkspaceExport
        fields = ["id", "status", "include_media", "size_bytes", "error", "created_at", "finished_at", "expires_at"]


def start(tenant, requested_by: str, include_media: bool):
    """Create and queue an export, or return the one already running."""
    from .tasks import build_export

    with transaction.atomic():
        running = WorkspaceExport.objects.select_for_update().filter(tenant=tenant, status__in=ACTIVE).first()
        if running:
            return running, False
        export = WorkspaceExport.objects.create(tenant=tenant, requested_by=requested_by, include_media=include_media)
        transaction.on_commit(lambda: build_export.delay(export.id))
    return export, True


class ExportsView(APIView):
    @extend_schema(responses=ExportSerializer(many=True))
    def get(self, request):
        qs = WorkspaceExport.objects.for_tenant(request.user.tenant)[:10]
        return Response(ExportSerializer(qs, many=True).data)

    @extend_schema(request=inline_serializer("ExportStart", {
        "include_media": serializers.BooleanField(required=False, default=True)}),
        responses={201: ExportSerializer, 409: ExportSerializer})
    def post(self, request):
        user = request.user
        if not user.can_approve:
            return Response({"detail": "Only people who can approve posts can export the workspace.",
                             "code": "not_approver"}, status=403)
        include = request.data.get("include_media", True)
        if not isinstance(include, bool):
            return Response({"include_media": ["true or false."]}, status=400)
        export, created = start(user.tenant, user.user_id, include)
        if created:
            from apps.audit.log import A, record
            record(user.tenant, A.EXPORT_STARTED, user, include_media=include)
        return Response(ExportSerializer(export).data, status=status.HTTP_201_CREATED if created else 409)


class ExportFileView(APIView):
    @extend_schema(responses=inline_serializer("ExportLink", {"url": serializers.URLField()}))
    def get(self, request, pk: int):
        export = get_object_or_404(WorkspaceExport.objects.for_tenant(request.user.tenant), pk=pk)
        if export.status != S.READY:
            return Response({"detail": "This export isn't ready (or has expired)."}, status=404)
        name = f"social-studio-export-{export.created_at:%Y-%m-%d}.zip"
        return Response({"url": storage.presigned_get(export.storage_key, name)})
