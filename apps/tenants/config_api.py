from django.conf import settings
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView


CONFIG_FIELDS = {
    "tiktok_direct_post": serializers.BooleanField(),
    "tiktok_photos": serializers.BooleanField(),
    "linkedin_organizations": serializers.BooleanField(),
    "analytics_meta": serializers.BooleanField(),
    "instagram_first_comment": serializers.BooleanField(),
    "ai_captions": serializers.BooleanField(),
    "timezone": serializers.CharField(help_text='The business time zone, or "" if Orqelo sent none'),
    "require_approval": serializers.BooleanField(),
    "approvals_supported": serializers.BooleanField(
        help_text="Orqelo sends the user's permissions, so approval can be required"),
    "can_approve": serializers.BooleanField(),
}


ServerConfigSerializer = inline_serializer("ServerConfig", CONFIG_FIELDS)


class ConfigView(APIView):
    """Server feature switches the UI needs to know (none are secrets), and the
    workspace's own settings."""

    @extend_schema(responses=ServerConfigSerializer)
    def get(self, request):
        return Response(self._data(request))

    @extend_schema(request=inline_serializer("ConfigUpdate", {
    "require_approval": serializers.BooleanField(),
    }), responses=ServerConfigSerializer)
    def patch(self, request):
        """Workspace settings. Only approvers may change them."""
        user = request.user
        value = request.data.get("require_approval")
        if not isinstance(value, bool):
            return Response({"require_approval": ["true or false."]}, status=400)
        if user.perms is None:
            return Response({"detail": "Orqelo doesn't send permissions yet, so approval can't be required.",
                             "code": "approvals_unsupported"}, status=409)
        if not user.can_approve:
            return Response({"detail": "Only people who can approve posts can change this.",
                             "code": "not_approver"}, status=403)
        user.tenant.require_approval = value
        user.tenant.save(update_fields=["require_approval"])
        return Response(self._data(request))

    @staticmethod
    def _data(request) -> dict:
        from apps.ai.llm import is_configured

        user = request.user
        return {
            "tiktok_direct_post": settings.TIKTOK_DIRECT_POST,
            "tiktok_photos": settings.TIKTOK_PHOTOS,
            "linkedin_organizations": settings.LINKEDIN_ORGANIZATIONS,
            "analytics_meta": settings.ANALYTICS_META,
            "instagram_first_comment": settings.INSTAGRAM_FIRST_COMMENT,
            "ai_captions": is_configured(),
            "timezone": user.tenant.timezone,
            "require_approval": user.tenant.require_approval,
            "approvals_supported": user.perms is not None,
            "can_approve": user.can_approve,
        }
