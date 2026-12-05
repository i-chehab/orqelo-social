import re
from datetime import timedelta

from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import BioClick, BioPage

MAX_LINKS = 20
RESERVED = {"admin", "api", "oauth", "static", "metrics", "healthz", "l"}
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$")


class LinkSerializer(serializers.Serializer):
    id = serializers.CharField(required=False, allow_blank=True, max_length=40)
    title = serializers.CharField(max_length=80)
    url = serializers.URLField(max_length=500)

    def validate_url(self, v):
        if not v.lower().startswith(("https://", "http://")):
            raise serializers.ValidationError("Use an http(s) link.")
        return v


class BioPageSerializer(serializers.ModelSerializer):
    links = LinkSerializer(many=True, required=False)
    public_url = serializers.SerializerMethodField()
    clicks = serializers.SerializerMethodField(help_text="clicks per link id, last 30 days")

    class Meta:
        model = BioPage
        fields = ["enabled", "slug", "title", "bio", "language", "avatar_url", "links", "show_recent_posts",
                  "public_url", "clicks", "updated_at"]
        read_only_fields = ["public_url", "clicks", "updated_at"]
        # Our own check (case-insensitive, reserved words, friendlier message).
        extra_kwargs = {"slug": {"validators": []}}

    def get_public_url(self, obj) -> str:
        return self.context["request"].build_absolute_uri(reverse("bio-page", args=[obj.slug])) if obj.slug else ""

    def get_clicks(self, obj) -> dict:
        if not obj.pk:
            return {}
        since = timezone.localdate() - timedelta(days=30)
        rows = BioClick.objects.filter(page=obj, day__gte=since).values("link_id").annotate(n=Sum("count"))
        return {r["link_id"]: r["n"] for r in rows}

    def validate_slug(self, v):
        v = v.lower().strip()
        if not SLUG_RE.match(v) or v in RESERVED:
            raise serializers.ValidationError("3-40 letters, numbers or dashes (e.g. acme-coffee).")
        taken = BioPage.objects.filter(slug=v)
        if self.instance:
            taken = taken.exclude(pk=self.instance.pk)
        if taken.exists():
            raise serializers.ValidationError("That address is taken.")
        return v

    def validate_language(self, v):
        if v not in ("en", "ar"):
            raise serializers.ValidationError("en or ar.")
        return v

    def validate_links(self, links):
        if len(links) > MAX_LINKS:
            raise serializers.ValidationError(f"Up to {MAX_LINKS} links.")
        seen = set()
        for link in links:  # keep ids stable so click counts follow the link
            if not link.get("id") or link["id"] in seen:
                link["id"] = BioPage.new_link_id()
            seen.add(link["id"])
        return links


class BioPageView(APIView):
    """The workspace's public link-in-bio page settings."""

    def _get(self, request):
        return BioPage.objects.filter(tenant=request.user.tenant).first()

    @extend_schema(responses=BioPageSerializer)
    def get(self, request):
        page = self._get(request)
        if page is None:
            t = request.user.tenant
            page = BioPage(tenant=t, title=t.name or "", slug="")
        return Response(BioPageSerializer(page, context={"request": request}).data)

    @extend_schema(request=BioPageSerializer, responses=BioPageSerializer)
    def put(self, request):
        page = self._get(request)
        ser = BioPageSerializer(page, data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        page = ser.save(tenant=request.user.tenant)
        return Response(BioPageSerializer(page, context={"request": request}).data)


