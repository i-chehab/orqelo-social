from django.conf import settings
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.tenants.limits import accounts_used

from .models import SocialAccount


class SocialAccountSerializer(serializers.ModelSerializer):
    access_token = serializers.CharField(write_only=True)
    refresh_token = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = SocialAccount
        fields = [
            "id", "platform", "external_id", "display_name", "status",
            "token_expires_at", "scopes", "extra", "created_at",
            "access_token", "refresh_token",
        ]
        read_only_fields = ["id", "status", "created_at"]


class SocialAccountViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Connected accounts.

    Normally accounts arrive through /api/v1/connect/{provider}/. POST here
    registers a token by hand, for testing.
    """

    serializer_class = SocialAccountSerializer
    queryset = SocialAccount.objects.none()  # for schema; real queryset below

    def get_queryset(self):
        return SocialAccount.objects.for_tenant(self.request.user.tenant).order_by("platform")

    def create(self, request, *args, **kwargs):
        if not settings.ALLOW_MANUAL_ACCOUNTS:
            return Response({"detail": "Connect accounts through /api/v1/connect/{provider}/."},
                            status=status.HTTP_403_FORBIDDEN)
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        tenant = self.request.user.tenant
        limit = tenant.limit("accounts")
        exists = SocialAccount.objects.filter(
            tenant=tenant, platform=serializer.validated_data["platform"],
            external_id=serializer.validated_data["external_id"],
        ).exists()
        if limit is not None and not exists and accounts_used(tenant) >= limit:
            raise serializers.ValidationError(
                {"detail": f"Your plan allows {limit} connected accounts.", "code": "account_limit"}
            )
        serializer.save(tenant=tenant)
        from apps.tenants.limits import notify_later
        notify_later(tenant)

    def perform_destroy(self, account):
        from apps.tenants.auth import require
        require(self.request.user, "accounts")
        from apps.posts.models import PostTarget

        from .lifecycle import disconnect

        busy = account.targets.filter(
            status__in=[PostTarget.Status.PUBLISHING, PostTarget.Status.PROCESSING]).exists()
        if busy:
            raise serializers.ValidationError(
                {"detail": "A post is being published to this account right now. Try again in a few minutes.",
                 "code": "account_busy"})
        from apps.audit.log import A, record
        record(account.tenant, A.ACCOUNT_DISCONNECTED, self.request.user, platform=account.platform,
               account=account.display_name or account.external_id)
        disconnect(account)
        from apps.tenants.limits import notify_later
        notify_later(account.tenant)


    @extend_schema(request=None, responses=inline_serializer("TikTokCreatorInfo", {
        "creator_nickname": serializers.CharField(),
        "creator_username": serializers.CharField(),
        "creator_avatar_url": serializers.CharField(),
        "privacy_level_options": serializers.ListField(child=serializers.CharField()),
        "comment_disabled": serializers.BooleanField(),
        "duet_disabled": serializers.BooleanField(),
        "stitch_disabled": serializers.BooleanField(),
        "max_video_post_duration_sec": serializers.IntegerField(),
    }))
    @action(detail=True, methods=["get"], url_path="tiktok-creator")
    def tiktok_creator(self, request, pk=None):
        """TikTok's live settings for this creator, which the composer must show
        before a direct post (nickname, privacy options, disabled interactions)."""
        from django.conf import settings

        from apps.accounts.oauth import tiktok as tiktok_oauth
        from apps.publishing.adapters import PublishError
        from apps.publishing.adapters.tiktok import TikTokAdapter

        account = self.get_object()
        if account.platform != "tiktok":
            return Response({"detail": "Not a TikTok account."}, status=400)
        if not settings.TIKTOK_DIRECT_POST:
            return Response({"detail": "Direct posting is off.", "code": "direct_post_off"}, status=409)
        try:
            tiktok_oauth.refresh_if_needed(account)
            info = TikTokAdapter(account).creator_info()
        except (PublishError, tiktok_oauth.RefreshFailed) as exc:
            return Response({"detail": f"TikTok: {exc}", "code": "tiktok_unavailable"}, status=502)
        keep = ("creator_nickname", "creator_username", "creator_avatar_url", "privacy_level_options",
                "comment_disabled", "duet_disabled", "stitch_disabled", "max_video_post_duration_sec")
        return Response({k: info.get(k) for k in keep})
