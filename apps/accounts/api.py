from rest_framework import mixins, serializers, viewsets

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

    def perform_destroy(self, account):
        from apps.posts.models import PostTarget

        from .lifecycle import disconnect

        busy = account.targets.filter(
            status__in=[PostTarget.Status.PUBLISHING, PostTarget.Status.PROCESSING]).exists()
        if busy:
            raise serializers.ValidationError(
                {"detail": "A post is being published to this account right now. Try again in a few minutes.",
                 "code": "account_busy"})
        disconnect(account)
