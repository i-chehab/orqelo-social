from django.conf import settings
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView


class ConfigView(APIView):
    """Server feature switches the UI needs to know (none are secrets)."""

    @extend_schema(responses=inline_serializer("ServerConfig", {
        "tiktok_direct_post": serializers.BooleanField(),
        "tiktok_photos": serializers.BooleanField(),
        "linkedin_organizations": serializers.BooleanField(),
        "analytics_meta": serializers.BooleanField(),
        "ai_captions": serializers.BooleanField(),
        "timezone": serializers.CharField(help_text='The business time zone, or "" if Orqelo sent none'),
    }))
    def get(self, request):
        from apps.ai.llm import is_configured

        return Response({
            "tiktok_direct_post": settings.TIKTOK_DIRECT_POST,
            "tiktok_photos": settings.TIKTOK_PHOTOS,
            "linkedin_organizations": settings.LINKEDIN_ORGANIZATIONS,
            "analytics_meta": settings.ANALYTICS_META,
            "ai_captions": is_configured(),
            "timezone": request.user.tenant.timezone,
        })
