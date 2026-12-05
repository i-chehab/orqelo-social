from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tenants.throttles import AIThrottle, TenantThrottle

from apps.accounts.models import Platform
from apps.tenants.limits import ai_used, usage

from . import captions
from .llm import LLMUnavailable
from .models import AIUsage


class CaptionsInput(serializers.Serializer):
    caption = serializers.CharField(max_length=5000)
    platforms = serializers.ListField(
        child=serializers.ChoiceField(choices=Platform.values), allow_empty=False, max_length=5
    )
    format = serializers.ChoiceField(choices=["feed", "carousel", "reel", "story"], default="feed")
    language = serializers.ChoiceField(choices=list(captions.LANGUAGE_RULES), default="auto")
    tone = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")


class CaptionsView(APIView):
    """Rewrite one draft caption for each platform (one AI call)."""

    throttle_classes = [TenantThrottle, AIThrottle]

    @extend_schema(
        request=CaptionsInput,
        responses=inline_serializer("CaptionVariants", {
            "variants": serializers.DictField(child=serializers.DictField()),
        }),
    )
    def post(self, request):
        data = CaptionsInput(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        tenant = request.user.tenant

        limit = tenant.limit("ai_captions_per_month")
        if limit is not None and ai_used(tenant) >= limit:
            return Response(
                {"detail": f"Your plan includes {limit} AI caption requests per month.",
                 "code": "ai_captions_per_month"},
                status=status.HTTP_403_FORBIDDEN,
            )

        platforms = list(dict.fromkeys(v["platforms"]))
        try:
            variants, completion = captions.generate(
                v["caption"], platforms, v["format"], v["language"], v["tone"],
                tenant_id=tenant.external_id,
            )
        except LLMUnavailable as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except captions.CaptionError as exc:
            return Response({"detail": f"{exc} Try again."}, status=status.HTTP_502_BAD_GATEWAY)

        from apps.tenants.limits import notify_later
        notify_later(tenant)
        AIUsage.objects.create(
            tenant=tenant, user_id=request.user.user_id, kind="captions",
            model=completion.model, input_tokens=completion.input_tokens,
            output_tokens=completion.output_tokens,
        )
        return Response({"variants": variants})


class UsageView(APIView):
    """Plan limits and what's used this month (UTC)."""

    @extend_schema(responses=inline_serializer("Usage", {
        "accounts": serializers.DictField(),
        "posts_per_month": serializers.DictField(),
        "ai_captions_per_month": serializers.DictField(),
    }))
    def get(self, request):
        return Response(usage(request.user.tenant))
