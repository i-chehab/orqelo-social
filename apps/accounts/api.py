from rest_framework import mixins, serializers, viewsets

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
        serializer.save(tenant=self.request.user.tenant)
