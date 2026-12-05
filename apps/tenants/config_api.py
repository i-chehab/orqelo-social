from django.conf import settings
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView


CONFIG_FIELDS = {
    "tiktok_direct_post": serializers.BooleanField(),
    "tiktok_photos": serializers.BooleanField(),
    "x_max_chars": serializers.IntegerField(),
    "x_allow_links": serializers.BooleanField(),
    "linkedin_organizations": serializers.BooleanField(),
    "analytics_meta": serializers.BooleanField(),
    "instagram_first_comment": serializers.BooleanField(),
    "comments_inbox": serializers.BooleanField(),
    "direct_uploads": serializers.BooleanField(),
    "ai_captions": serializers.BooleanField(),
    "timezone": serializers.CharField(help_text='The business time zone, or "" if Orqelo sent none'),
    "require_approval": serializers.BooleanField(),
    "approvals_supported": serializers.BooleanField(
        help_text="Orqelo sends the user's permissions, so approval can be required"),
    "can_approve": serializers.BooleanField(),
    "utm_domains": serializers.ListField(child=serializers.CharField(),
                                         help_text="Links to these sites get tracking tags; empty = off"),
    "utm_campaign": serializers.CharField(help_text='Default utm_campaign ("social" when blank)'),
    "monthly_report_language": serializers.CharField(help_text='"en" or "ar": a PDF report each month; "" = off'),
    "calendar_seasons": serializers.ListField(child=serializers.CharField(),
                                              help_text="Holiday sets shown on the calendar"),
}

SEASON_SETS = ["islamic", "shopping", "lb", "ae", "sa", "qa", "kw", "bh", "om", "eg", "jo"]


ServerConfigSerializer = inline_serializer("ServerConfig", CONFIG_FIELDS)


class ConfigView(APIView):
    """Server feature switches the UI needs to know (none are secrets), and the
    workspace's own settings."""

    @extend_schema(responses=ServerConfigSerializer)
    def get(self, request):
        return Response(self._data(request))

    @extend_schema(request=inline_serializer("ConfigUpdate", {
        "require_approval": serializers.BooleanField(required=False),
        "utm_domains": serializers.ListField(child=serializers.CharField(), required=False),
        "utm_campaign": serializers.CharField(required=False, allow_blank=True, max_length=80),
        "monthly_report_language": serializers.ChoiceField(choices=["", "en", "ar"], required=False),
        "calendar_seasons": serializers.ListField(child=serializers.ChoiceField(choices=SEASON_SETS), required=False),
    }), responses=ServerConfigSerializer)
    def patch(self, request):
        """Workspace settings. Only approvers may change them."""
        from apps.posts import utm

        user = request.user
        if not user.can_approve:
            return Response({"detail": "Only people who can approve posts can change this.",
                             "code": "not_approver"}, status=403)
        tenant = user.tenant
        fields = []
        if "utm_domains" in request.data:
            try:
                tenant.utm_domains = utm.clean_domains(request.data["utm_domains"])
            except ValueError as exc:
                return Response({"utm_domains": [str(exc)]}, status=400)
            fields.append("utm_domains")
        if "utm_campaign" in request.data:
            tenant.utm_campaign = " ".join(str(request.data["utm_campaign"] or "").split())[:80]
            fields.append("utm_campaign")
        if "monthly_report_language" in request.data:
            lang = request.data["monthly_report_language"]
            if lang not in ("", "en", "ar"):
                return Response({"monthly_report_language": ['"", "en" or "ar".']}, status=400)
            tenant.monthly_report_language = lang
            fields.append("monthly_report_language")
        if "calendar_seasons" in request.data:
            sets = request.data["calendar_seasons"]
            if not isinstance(sets, list) or any(s not in SEASON_SETS for s in sets):
                return Response({"calendar_seasons": [f"A list of: {', '.join(SEASON_SETS)}."]}, status=400)
            tenant.calendar_seasons = [s for s in SEASON_SETS if s in sets]
            fields.append("calendar_seasons")
        if fields:
            tenant.save(update_fields=fields)
            from apps.audit.log import A, record
            record(tenant, A.SETTINGS_CHANGED, user, fields=fields)
        if "require_approval" not in request.data:
            return Response(self._data(request))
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
        from apps.audit.log import A, record
        record(user.tenant, A.SETTINGS_CHANGED, user, fields=["require_approval"], require_approval=value)
        return Response(self._data(request))

    @staticmethod
    def _data(request) -> dict:
        from apps.ai.llm import is_configured

        user = request.user
        return {
            "tiktok_direct_post": settings.TIKTOK_DIRECT_POST,
            "tiktok_photos": settings.TIKTOK_PHOTOS,
            "x_max_chars": settings.X_MAX_CHARS,
            "x_allow_links": settings.X_ALLOW_LINKS,
            "linkedin_organizations": settings.LINKEDIN_ORGANIZATIONS,
            "analytics_meta": settings.ANALYTICS_META,
            "instagram_first_comment": settings.INSTAGRAM_FIRST_COMMENT,
            "comments_inbox": settings.COMMENTS_INBOX,
            "direct_uploads": settings.S3_DIRECT_UPLOADS,
            "ai_captions": is_configured(),
            "timezone": user.tenant.timezone,
            "require_approval": user.tenant.require_approval,
            "approvals_supported": user.perms is not None,
            "can_approve": user.can_approve,
            "utm_domains": user.tenant.utm_domains or [],
            "utm_campaign": user.tenant.utm_campaign,
            "monthly_report_language": user.tenant.monthly_report_language,
            "calendar_seasons": user.tenant.calendar_seasons or [],
        }
