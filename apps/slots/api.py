from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import SocialAccount

from .logic import best_free_time, next_free_slot
from .models import QueueSlot


class SlotSerializer(serializers.ModelSerializer):
    class Meta:
        model = QueueSlot
        fields = ["weekday", "time", "timezone"]

    def validate_weekday(self, v):
        if not 0 <= v <= 6:
            raise serializers.ValidationError("0 (Monday) to 6 (Sunday).")
        return v

    def validate_timezone(self, v):
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise serializers.ValidationError("Unknown time zone.")
        return v


class SlotsView(APIView):
    """The workspace's weekly posting times. PUT replaces the whole list."""

    @extend_schema(responses=SlotSerializer(many=True))
    def get(self, request):
        return Response(SlotSerializer(QueueSlot.objects.filter(tenant=request.user.tenant), many=True).data)

    @extend_schema(request=SlotSerializer(many=True), responses=SlotSerializer(many=True))
    def put(self, request):
        data = SlotSerializer(data=request.data, many=True)
        data.is_valid(raise_exception=True)
        tenant = request.user.tenant
        unique = {(s["weekday"], s["time"]): s for s in data.validated_data}
        if len(unique) > 100:
            raise serializers.ValidationError("At most 100 posting times.")
        with transaction.atomic():
            QueueSlot.objects.filter(tenant=tenant).delete()
            QueueSlot.objects.bulk_create([QueueSlot(tenant=tenant, **s) for s in unique.values()])
        return self.get(request)


class NextSlotView(APIView):
    """Next posting time where none of the given accounts already has a post."""

    @extend_schema(
        parameters=[
            OpenApiParameter("account_ids", str, required=True, description="comma-separated"),
            OpenApiParameter("exclude_post", int, description="post being edited"),
        ],
        responses=inline_serializer("NextSlot", {"scheduled_at": serializers.DateTimeField(allow_null=True)}),
    )
    def get(self, request):
        try:
            ids = [int(x) for x in request.query_params.get("account_ids", "").split(",") if x]
            exclude = int(request.query_params["exclude_post"]) if request.query_params.get("exclude_post") else None
        except ValueError:
            raise serializers.ValidationError({"account_ids": "Comma-separated account IDs."})
        tenant = request.user.tenant
        ids = list(SocialAccount.objects.filter(tenant=tenant, id__in=ids).values_list("id", flat=True))
        when = next_free_slot(tenant, ids, exclude_post_id=exclude)
        return Response({"scheduled_at": when.isoformat() if when else None})


class BestTimeView(APIView):
    """A posting time for the composer's "Best time" button: the soonest free
    time in one of the workspace's best slots, or the next queue slot when
    there aren't enough measured posts yet."""

    @extend_schema(
        parameters=[
            OpenApiParameter("account_ids", str, required=True, description="comma-separated"),
            OpenApiParameter("exclude_post", int, description="post being edited"),
        ],
        responses=inline_serializer("BestTimeSuggestion", {
            "scheduled_at": serializers.DateTimeField(allow_null=True),
            "source": serializers.ChoiceField(choices=["best_time", "queue", "none"]),
            "slot": inline_serializer("BestTimeSlot", {
                "weekday": serializers.IntegerField(help_text="0 = Monday"),
                "hour": serializers.IntegerField(),
                "posts": serializers.IntegerField(),
                "avg_engagement": serializers.FloatField(),
            }, allow_null=True),
        }),
    )
    def get(self, request):
        try:
            ids = [int(x) for x in request.query_params.get("account_ids", "").split(",") if x]
            exclude = int(request.query_params["exclude_post"]) if request.query_params.get("exclude_post") else None
        except ValueError:
            raise serializers.ValidationError({"account_ids": "Comma-separated account IDs."})
        tenant = request.user.tenant
        ids = list(SocialAccount.objects.filter(tenant=tenant, id__in=ids).values_list("id", flat=True))
        when, slot = best_free_time(tenant, ids, exclude_post_id=exclude)
        if when:
            return Response({"scheduled_at": when.isoformat(), "source": "best_time", "slot": slot})
        when = next_free_slot(tenant, ids, exclude_post_id=exclude)
        if when:
            return Response({"scheduled_at": when.isoformat(), "source": "queue", "slot": None})
        return Response({"scheduled_at": None, "source": "none", "slot": None})
