import json
import logging
import uuid
from datetime import date, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter, extend_schema, extend_schema_field, extend_schema_view, inline_serializer,
)
from rest_framework import mixins, parsers, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import SocialAccount
from apps.publishing.adapters import PermanentError, get_adapter
from apps.tenants.limits import LimitReached, check_posts, notify_later
from apps.tenants.limits import warnings as limit_warnings
from apps.tenants.throttles import TenantThrottle, UploadThrottle

from . import activity, approval, bulk, media_tags, probe, storage
from .models import CalendarNote, MediaAsset, PendingUpload, PostTemplate, Post, PostActivity, PostMedia, PostTarget, Snippet

S = PostTarget.Status
EDITABLE = {S.DRAFT, S.SCHEDULED, S.FAILED, S.CANCELLED}


log = logging.getLogger(__name__)
BULK_CREATE_MAX = 50
THUMB_MAX_BYTES = 500 * 1024
THUMB_MAX_SIDE = 1280


class PostPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 500


# ------------------------------------------------------------------ media
class MediaAssetSerializer(serializers.ModelSerializer):
    file = serializers.FileField(write_only=True)
    used_in = serializers.IntegerField(read_only=True, required=False,
                                       help_text="Number of posts using this file (list only)")

    class Meta:
        model = MediaAsset
        fields = [
            "id", "kind", "public_url", "mime_type", "size_bytes",
            "width", "height", "duration_seconds", "created_at", "used_in", "original_name", "tags",
            "thumbnail_url", "file",
        ]
        read_only_fields = [
            "id", "kind", "public_url", "mime_type", "size_bytes", "created_at", "original_name", "thumbnail_url",
        ]

    tags = serializers.ListField(child=serializers.CharField(allow_blank=True), required=False,
                                 help_text="Labels; trimmed, lower-cased, max 20 of 40 characters")

    def validate_tags(self, value):
        try:
            return media_tags.normalize(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))

    def validate_file(self, f):
        # The type comes from the file's bytes, not the name or the browser's
        # Content-Type: a PNG renamed .jpg is stored as what it really is.
        found = probe.sniff(f)
        kind = storage.ALLOWED_TYPES.get(found.mime or "")
        if not kind:
            raise serializers.ValidationError(
                "This file isn't a JPEG, PNG, MP4 or MOV (checked from its contents).")
        if f.size > storage.MAX_BYTES[kind]:
            raise serializers.ValidationError(f"{kind} too large.")
        if kind == "image" and not found.width:
            raise serializers.ValidationError("Couldn't read this image's size; the file may be damaged.")
        f.probe = found
        return f

    def create(self, data):
        f = data.pop("file")
        found: probe.Probe = f.probe
        # Measured values win; the client's are kept only where the file
        # couldn't be measured (e.g. an unusual video layout).
        for k in ("width", "height", "duration_seconds"):
            if getattr(found, k) is not None:
                data[k] = getattr(found, k)
        tenant = self.context["request"].user.tenant
        key, url = storage.upload(tenant.external_id, f, found.mime)
        return MediaAsset.objects.create(
            tenant=tenant,
            kind=storage.ALLOWED_TYPES[found.mime],
            storage_key=key,
            public_url=url,
            mime_type=found.mime,
            size_bytes=f.size,
            original_name=(f.name or "")[:255],
            **data,
        )


class MediaUpdateSerializer(serializers.ModelSerializer):
    """Rename a file or change its tags."""

    tags = serializers.ListField(child=serializers.CharField(allow_blank=True), required=False)

    class Meta:
        model = MediaAsset
        fields = ["original_name", "tags"]
        extra_kwargs = {"original_name": {"max_length": 255}}

    def validate_tags(self, value):
        try:
            return media_tags.normalize(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))

    def to_representation(self, instance):
        instance.used_in = instance.postmedia_set.values("post").distinct().count()
        return MediaAssetSerializer(instance, context=self.context).data


@extend_schema_view(
    list=extend_schema(parameters=[
        OpenApiParameter("kind", str, enum=["image", "video"]),
        OpenApiParameter("unused", bool, description="only files not in any post"),
        OpenApiParameter("q", str, description="text in the file name or a tag"),
        OpenApiParameter("tag", str, description="has this tag (repeat for all of several)", many=True),
    ]),
    partial_update=extend_schema(request=MediaUpdateSerializer, responses=MediaAssetSerializer),
)
class MediaAssetViewSet(
    mixins.UpdateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Media library. Files in use by a post can't be deleted."""

    serializer_class = MediaAssetSerializer
    queryset = MediaAsset.objects.none()
    pagination_class = PostPagination
    parser_classes = [parsers.MultiPartParser, parsers.JSONParser]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        if self.action == "partial_update":
            return MediaUpdateSerializer
        return MediaAssetSerializer

    def get_throttles(self):
        if self.action == "create":
            return [TenantThrottle(), UploadThrottle()]
        return super().get_throttles()

    def get_queryset(self):
        qs = (
            MediaAsset.objects.for_tenant(self.request.user.tenant)
            .annotate(used_in=Count("postmedia__post", distinct=True))
            .order_by("-created_at")
        )
        p = self.request.query_params
        if p.get("kind") in ("image", "video"):
            qs = qs.filter(kind=p["kind"])
        if p.get("unused") in ("1", "true"):
            qs = qs.filter(used_in=0)
        for tag in p.getlist("tag")[:5]:
            if (tag := media_tags.clean(tag)):
                qs = qs.filter(tags__contains=[tag])
        if (q := p.get("q", "").strip()[:100]):
            qs = qs.filter(Q(original_name__icontains=q) | Q(tags__contains=[media_tags.clean(q)]))
        return qs

    @extend_schema(request={"multipart/form-data": inline_serializer("ThumbnailUpload", {
        "file": serializers.ImageField(help_text=f"JPEG, up to {THUMB_MAX_BYTES // 1024} KB and {THUMB_MAX_SIDE}px")})},
        responses=MediaAssetSerializer)
    @action(detail=True, methods=["post"], parser_classes=[parsers.MultiPartParser])
    def thumbnail(self, request, pk=None):
        """Set a video's thumbnail: a frame the browser grabbed, as a small JPEG.
        Replaces the previous one."""
        asset = self.get_object()
        if asset.kind != MediaAsset.Kind.VIDEO:
            return Response({"detail": "Only videos get thumbnails."}, status=400)
        f = request.FILES.get("file")
        if f is None or f.size > THUMB_MAX_BYTES:
            return Response({"file": [f"A JPEG up to {THUMB_MAX_BYTES // 1024} KB."]}, status=400)
        found = probe.sniff(f)
        if found.mime != "image/jpeg" or not found.width or max(found.width, found.height or 0) > THUMB_MAX_SIDE:
            return Response({"file": [f"A JPEG up to {THUMB_MAX_SIDE}px on its longest side."]}, status=400)
        old = asset.thumbnail_key
        key, url = storage.upload_private(f"{asset.tenant.external_id}/thumbs/{uuid.uuid4().hex}.jpg", f, "image/jpeg")
        asset.thumbnail_key, asset.thumbnail_url = key, url
        asset.save(update_fields=["thumbnail_key", "thumbnail_url"])
        if old:
            try:
                storage.delete(old)
            except Exception:
                log.warning("Couldn't delete old thumbnail %s", old)
        asset.used_in = asset.postmedia_set.values("post").distinct().count()
        return Response(MediaAssetSerializer(asset, context=self.get_serializer_context()).data)

    @extend_schema(request=inline_serializer("DirectUploadStart", {
        "name": serializers.CharField(max_length=255),
        "content_type": serializers.ChoiceField(choices=list(storage.ALLOWED_TYPES)),
        "size": serializers.IntegerField(min_value=1),
    }), responses=inline_serializer("DirectUploadTicket", {
        "upload_id": serializers.IntegerField(), "url": serializers.CharField(),
        "headers": serializers.DictField(child=serializers.CharField(), help_text="send exactly these with the PUT"),
        "expires_at": serializers.DateTimeField(),
    }))
    @action(detail=False, methods=["post"], url_path="upload-url")
    def upload_url(self, request):
        """Start a direct upload: the browser PUTs the file to the returned URL
        (straight into the bucket), then calls complete. Needs CORS on the bucket;
        409 direct_uploads_off when the server doesn't use them."""
        if not settings.S3_DIRECT_UPLOADS:
            return Response({"detail": "Direct uploads aren't turned on.", "code": "direct_uploads_off"}, status=409)
        ctype = request.data.get("content_type")
        kind = storage.ALLOWED_TYPES.get(ctype or "")
        try:
            size = int(request.data.get("size"))
        except (TypeError, ValueError):
            size = 0
        if not kind:
            return Response({"content_type": ["JPEG, PNG, MP4 or MOV."]}, status=400)
        if not 0 < size <= storage.MAX_BYTES[kind]:
            return Response({"size": [f"{kind} too large."]}, status=400)
        tenant = request.user.tenant
        key = storage.new_key(tenant.external_id, ctype)
        expires = timezone.now() + timedelta(hours=1)
        pending = PendingUpload.objects.create(
            tenant=tenant, storage_key=key, content_type=ctype, size_bytes=size,
            original_name=str(request.data.get("name") or "")[:255], expires_at=expires)
        return Response({
            "upload_id": pending.id, "url": storage.presigned_put(key, ctype, size),
            "headers": {"Content-Type": ctype}, "expires_at": expires,
        }, status=201)

    @extend_schema(request=inline_serializer("DirectUploadDone", {
        "upload_id": serializers.IntegerField(),
        "tags": serializers.ListField(child=serializers.CharField(), required=False),
    }), responses={201: MediaAssetSerializer})
    @action(detail=False, methods=["post"], url_path="complete")
    def complete_upload(self, request):
        """Finish a direct upload: the server checks what actually arrived in
        the bucket (size, and type/size/duration from the file's own bytes)
        before it becomes a media file. A bad file is deleted from the bucket."""
        tenant = request.user.tenant
        pending = PendingUpload.objects.filter(tenant=tenant, id=request.data.get("upload_id")).first()
        if pending is None:
            return Response({"detail": "Unknown or expired upload."}, status=404)
        head = storage.head(pending.storage_key)
        if head is None:
            return Response({"detail": "The file didn't arrive; upload it again.", "code": "missing"}, status=409)
        size = int(head.get("ContentLength") or 0)

        def reject(msg):
            storage.delete(pending.storage_key)
            pending.delete()
            return Response({"file": [msg]}, status=400)

        if size != pending.size_bytes:
            return reject("The uploaded file isn't the size announced.")
        found = probe.sniff(storage.RangeReader(pending.storage_key, size))
        kind = storage.ALLOWED_TYPES.get(found.mime or "")
        if not kind or found.mime != pending.content_type:
            return reject("This file isn't a JPEG, PNG, MP4 or MOV (checked from its contents).")
        if size > storage.MAX_BYTES[kind]:
            return reject(f"{kind} too large.")
        if kind == "image" and not found.width:
            return reject("Couldn't read this image's size; the file may be damaged.")
        try:
            tags = media_tags.normalize(request.data.get("tags") or [])
        except ValueError as exc:
            return Response({"tags": [str(exc)]}, status=400)
        with transaction.atomic():
            asset = MediaAsset.objects.create(
                tenant=tenant, kind=kind, storage_key=pending.storage_key,
                public_url=storage.public_url(pending.storage_key), mime_type=found.mime, size_bytes=size,
                original_name=pending.original_name, width=found.width, height=found.height,
                duration_seconds=found.duration_seconds, tags=tags,
            )
            pending.delete()
        asset.used_in = 0
        return Response(MediaAssetSerializer(asset, context=self.get_serializer_context()).data, status=201)

    @extend_schema(responses=inline_serializer("MediaTag", {
        "tag": serializers.CharField(), "count": serializers.IntegerField()}, many=True))
    @action(detail=False, methods=["get"], pagination_class=None)
    def tags(self, request):
        """Every tag in this workspace's library with how many files have it,
        most used first."""
        counts: dict[str, int] = {}
        for tags in MediaAsset.objects.for_tenant(request.user.tenant).exclude(tags=[]).values_list("tags", flat=True):
            for t in tags:
                counts[t] = counts.get(t, 0) + 1
        return Response([{"tag": t, "count": n} for t, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))])

    @extend_schema(request=inline_serializer("MediaBulkTag", {
        "ids": serializers.ListField(child=serializers.IntegerField(), max_length=200),
        "add": serializers.ListField(child=serializers.CharField(), required=False),
        "remove": serializers.ListField(child=serializers.CharField(), required=False),
    }), responses=inline_serializer("MediaBulkTagResult", {"updated": serializers.IntegerField()}))
    @action(detail=False, methods=["post"], url_path="bulk-tag")
    def bulk_tag(self, request):
        """Add and/or remove tags on several files at once."""
        ids = request.data.get("ids")
        if not isinstance(ids, list) or not ids or len(ids) > 200 or not all(isinstance(i, int) for i in ids):
            raise serializers.ValidationError({"ids": "1 to 200 file IDs."})
        try:
            add = media_tags.normalize(request.data.get("add") or [])
            remove = set(media_tags.normalize(request.data.get("remove") or []))
        except ValueError as exc:
            raise serializers.ValidationError({"tags": str(exc)})
        updated = 0
        with transaction.atomic():
            for a in MediaAsset.objects.for_tenant(request.user.tenant).filter(id__in=ids).select_for_update():
                try:
                    new = media_tags.normalize([t for t in a.tags if t not in remove] + add)
                except ValueError as exc:
                    raise serializers.ValidationError({"tags": f"{a.original_name or a.id}: {exc}"})
                if new != a.tags:
                    a.tags = new
                    a.save(update_fields=["tags"])
                    updated += 1
        return Response({"updated": updated})

    def perform_destroy(self, asset):
        if asset.used_in:
            raise serializers.ValidationError(
                {"detail": f"This file is used in {asset.used_in} post(s); remove it there first."}
            )
        try:
            storage.delete(asset.storage_key)
            if asset.thumbnail_key:
                storage.delete(asset.thumbnail_key)
        except Exception as exc:
            raise serializers.ValidationError({"detail": f"Couldn't delete the file: {exc}"})
        from apps.audit.log import A, record
        record(asset.tenant, A.MEDIA_DELETED, self.request.user, name=asset.original_name or asset.storage_key,
               kind=asset.kind)
        asset.delete()


# ------------------------------------------------------------------ posts
class PostTargetSerializer(serializers.ModelSerializer):
    platform = serializers.CharField(source="account.platform", read_only=True)
    account_name = serializers.CharField(source="account.display_name", read_only=True)
    metrics = serializers.SerializerMethodField()

    def get_metrics(self, target) -> dict | None:
        snaps = {m.kind: m for m in target.metrics.all()}
        snap = snaps.get("d7") or snaps.get("d1")
        return {"kind": snap.kind, "captured_at": snap.captured_at, **snap.metrics} if snap else None

    class Meta:
        model = PostTarget
        fields = [
            "id", "account", "platform", "account_name", "status", "publish_at",
            "caption_override", "options", "attempts", "external_post_id",
            "external_url", "last_error", "published_at", "metrics",
        ]
        read_only_fields = fields


class PostActivitySerializer(serializers.ModelSerializer):
    class Meta:
        model = PostActivity
        fields = ["id", "at", "actor", "actor_name", "action", "account_name", "platform", "detail"]
        read_only_fields = fields


class PostSerializer(serializers.ModelSerializer):
    account_ids = serializers.ListField(
        child=serializers.IntegerField(), write_only=True, allow_empty=False
    )
    media_ids = serializers.ListField(
        child=serializers.IntegerField(), write_only=True, required=False, default=list
    )
    target_options = serializers.DictField(
        child=serializers.DictField(), write_only=True, required=False, default=dict,
        help_text='Per-account options keyed by account id, e.g. {"12": {"share_to_feed": true}}',
    )
    target_captions = serializers.DictField(
        child=serializers.CharField(allow_blank=True), write_only=True, required=False,
        help_text='Per-account caption overrides keyed by account id; "" = use the main caption',
    )
    media_alt = serializers.DictField(
        child=serializers.CharField(allow_blank=True, max_length=1000), required=False,
        help_text='Alt text per image, keyed by media id. Read: the stored values.',
    )
    media = MediaAssetSerializer(many=True, read_only=True)
    targets = PostTargetSerializer(many=True, read_only=True)

    class Meta:
        model = Post
        fields = [
            "id", "format", "caption", "scheduled_at", "media", "targets",
            "created_by", "created_by_name", "created_at", "updated_at",
            "approval", "approval_by_name", "approval_at", "approval_note",
            "repeat_weeks", "repeat_until", "repeated_from", "utm_campaign",
            "account_ids", "media_ids", "target_options", "target_captions", "media_alt",
        ]
        read_only_fields = ["id", "created_by", "created_by_name", "created_at", "updated_at",
                            "approval", "approval_by_name", "approval_at", "approval_note",
                            "repeated_from"]
        extra_kwargs = {
            "repeat_weeks": {"min_value": 1, "max_value": 52,
                             "help_text": "Repeat every N weeks after it goes out; null = once"},
            "repeat_until": {"help_text": "Last day (business time zone) a copy may be scheduled"},
            "utm_campaign": {"help_text": "utm_campaign for tracked links; blank = workspace default"},
        }

    def to_representation(self, post):
        data = super().to_representation(post)
        data["media_alt"] = {str(pm.asset_id): pm.alt_text for pm in post.postmedia_set.all() if pm.alt_text}
        return data

    def validate_scheduled_at(self, value):
        if value and value < timezone.now() - timezone.timedelta(minutes=1):
            raise serializers.ValidationError("scheduled_at is in the past.")
        return value

    def validate(self, attrs):
        tenant = self.context["request"].user.tenant
        until = attrs.get("repeat_until")
        if until and until < timezone.localdate():
            raise serializers.ValidationError({"repeat_until": "That day has passed."})
        if "account_ids" in attrs:
            ids = attrs["account_ids"]
            accounts = list(SocialAccount.objects.for_tenant(tenant).filter(id__in=ids))
            if len(accounts) != len(set(ids)):
                raise serializers.ValidationError({"account_ids": "Unknown account."})
            attrs["_accounts"] = accounts
        if "media_ids" in attrs:
            ids = attrs["media_ids"]
            found = {m.id: m for m in MediaAsset.objects.for_tenant(tenant).filter(id__in=ids)}
            if len(found) != len(set(ids)):
                raise serializers.ValidationError({"media_ids": "Unknown media."})
            attrs["_media"] = [found[i] for i in ids]
        return attrs

    @transaction.atomic
    def create(self, data):
        accounts = data.pop("_accounts")
        media = data.pop("_media", [])
        options = data.pop("target_options", {})
        captions = data.pop("target_captions", {})
        alts = data.pop("media_alt", {})
        data.pop("account_ids"), data.pop("media_ids", None)
        user = self.context["request"].user
        post = Post.objects.create(tenant=user.tenant, created_by=user.user_id,
                                   created_by_name=getattr(user, "user_name", "") or "", **data)
        _set_media(post, media, alts)
        for acc in accounts:
            PostTarget.objects.create(post=post, account=acc, options=options.get(str(acc.id), {}),
                                      caption_override=captions.get(str(acc.id), ""))
        sent = _apply_schedule(post, user, is_new=True)
        activity.record(post, activity.A.CREATED, user,
                        scheduled_at=post.scheduled_at.isoformat() if post.scheduled_at else None,
                        source=self.context.get("source"))
        if sent:
            approval.submitted(post, user)
        return post

    @transaction.atomic
    def update(self, post, data):
        if post.targets.exclude(status__in=EDITABLE).exists():
            raise serializers.ValidationError("Post is publishing or published; it can't be edited.")
        accounts = data.pop("_accounts", None)
        media = data.pop("_media", None)
        options = data.pop("target_options", None)
        captions = data.pop("target_captions", None)
        alts = data.pop("media_alt", None)
        data.pop("account_ids", None), data.pop("media_ids", None)
        before = activity.snapshot(post)
        for k, v in data.items():
            setattr(post, k, v)
        post.save()
        if media is not None:
            _set_media(post, media, alts or {})
        elif alts is not None:
            for pm in post.postmedia_set.all():
                pm.alt_text = alts.get(str(pm.asset_id), "").strip()
                pm.save(update_fields=["alt_text"])
        if accounts is not None:
            keep = {a.id for a in accounts}
            post.targets.exclude(account_id__in=keep).delete()
            for acc in accounts:
                PostTarget.objects.get_or_create(post=post, account=acc)
        if options is not None:
            for t in post.targets.all():
                t.options = options.get(str(t.account_id), t.options)
                t.save(update_fields=["options"])
        if captions is not None:
            for t in post.targets.all():
                t.caption_override = captions.get(str(t.account_id), "")
                t.save(update_fields=["caption_override"])
        user = self.context["request"].user
        sent = _apply_schedule(post, user)
        change = activity.diff(before, activity.snapshot(post))
        if change:
            activity.record(post, activity.A.EDITED, user, **change)
        if sent:
            approval.submitted(post, user)
        return post


def _first_error(detail) -> str:
    """The first readable message in a DRF error structure."""
    if isinstance(detail, dict):
        return _first_error(next(iter(detail.values()))) if detail else "Couldn't change it."
    if isinstance(detail, list):
        return _first_error(detail[0]) if detail else "Couldn't change it."
    return str(detail)[:300]


def _set_media(post: Post, media: list[MediaAsset], alts: dict | None = None) -> None:
    alts = alts or {}
    PostMedia.objects.filter(post=post).delete()
    PostMedia.objects.bulk_create([
        PostMedia(post=post, asset=m, position=i, alt_text=(alts.get(str(m.id)) or "").strip())
        for i, m in enumerate(media)
    ])


def _apply_schedule(post: Post, user=None, *, is_new: bool = False) -> bool:
    """Validate every target with its adapter, then set status from scheduled_at
    and the approval state. Returns True when the post was just submitted for
    approval (the caller records it once the save is complete)."""
    sent = approval.decide(post, user, is_new=is_new) if user is not None else False
    post.save(update_fields=["approval", "approval_by", "approval_by_name", "approval_at",
                             "approval_note", "updated_at"])
    go = post.scheduled_at and approval.released(post)
    if post.scheduled_at:
        try:
            check_posts(post.tenant, post.scheduled_at, post.targets.count(), exclude_post_id=post.id)
        except LimitReached as exc:
            raise serializers.ValidationError({"detail": str(exc), "code": exc.key})
        notify_later(post.tenant)
    errors = {}
    for t in post.targets.select_related("account"):
        if post.scheduled_at:
            try:
                get_adapter(t.account).validate(t)
            except PermanentError as exc:
                errors[str(t.account_id)] = str(exc)
                continue
        t.status = S.SCHEDULED if go else S.DRAFT
        t.publish_at = post.scheduled_at
        t.attempts, t.state, t.last_error, t.error_kind = 0, {}, "", ""
        t.save()
    if errors:
        raise serializers.ValidationError({"targets": errors})
    return sent


@extend_schema_view(list=extend_schema(parameters=[
    OpenApiParameter("from", OpenApiTypes.DATETIME, description="scheduled_at >= from"),
    OpenApiParameter("to", OpenApiTypes.DATETIME, description="scheduled_at < to"),
    OpenApiParameter("status", str, description="has a target with this status"),
    OpenApiParameter("unscheduled", bool, description="only posts without scheduled_at"),
    OpenApiParameter("approval", str, enum=["pending", "approved", "rejected"]),
    OpenApiParameter("q", str, description="text in the caption or a per-account caption"),
    OpenApiParameter("account", int, description="has a target on this account"),
]))
class PostViewSet(viewsets.ModelViewSet):
    serializer_class = PostSerializer
    queryset = Post.objects.none()
    pagination_class = PostPagination

    def get_queryset(self):
        qs = (
            Post.objects.for_tenant(self.request.user.tenant)
            .prefetch_related("media", "postmedia_set", "targets__account", "targets__metrics")
        )
        if self.action != "list":
            return qs
        p = self.request.query_params
        for key, lookup in (("from", "scheduled_at__gte"), ("to", "scheduled_at__lt")):
            if p.get(key):
                value = parse_datetime(p[key])
                if value is None:
                    raise serializers.ValidationError({key: "Use an ISO 8601 datetime."})
                qs = qs.filter(**{lookup: value})
        if p.get("status"):
            qs = qs.filter(targets__status=p["status"]).distinct()
        if p.get("approval") in ("pending", "approved", "rejected"):
            qs = qs.filter(approval=p["approval"])
        if p.get("unscheduled") in ("1", "true"):
            qs = qs.filter(scheduled_at__isnull=True)
        if p.get("q", "").strip():
            q = p["q"].strip()[:200]
            qs = qs.filter(Q(caption__icontains=q) | Q(targets__caption_override__icontains=q)).distinct()
        if p.get("account"):
            if not str(p["account"]).isdigit():
                raise serializers.ValidationError({"account": "An account ID."})
            qs = qs.filter(targets__account_id=int(p["account"])).distinct()
        return qs

    def perform_destroy(self, post):
        if post.targets.exclude(status__in=EDITABLE).exists():
            raise serializers.ValidationError("Can't delete a post that is publishing or published.")
        from apps.audit.log import A, record

        from . import repeat
        repeat.before_delete(post, self.request.user)
        record(post.tenant, A.POST_DELETED, self.request.user, post_id=post.id, caption=(post.caption or "")[:100])
        post.delete()

    @extend_schema(request=None, responses=PostSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        post = self.get_object()
        n = post.targets.filter(status__in=[S.SCHEDULED, S.QUEUED, S.DRAFT]).update(
            status=S.CANCELLED, updated_at=timezone.now()
        )
        if n:
            activity.record(post, activity.A.CANCELLED, request.user, count=n)
        return Response(self.get_serializer(post).data)

    @extend_schema(request=None, responses=PostSerializer)
    @action(detail=True, methods=["post"], url_path="publish-now")
    def publish_now(self, request, pk=None):
        post = self.get_object()
        if post.targets.exclude(status__in=EDITABLE).exists():
            return Response({"detail": "Already publishing."}, status=status.HTTP_409_CONFLICT)
        if request.user.approval_enforced:
            return Response({"detail": "Posts need an approver here: schedule it to submit it for approval.",
                             "code": "approval_required"}, status=status.HTTP_403_FORBIDDEN)
        with transaction.atomic():
            post.scheduled_at = timezone.now()
            post.save(update_fields=["scheduled_at", "updated_at"])
            if post.approval in (Post.Approval.PENDING, Post.Approval.REJECTED):
                approval.approve(post, request.user)  # an approver publishing it is approving it
                approved_now = True
            else:
                approved_now = False
            try:
                _apply_schedule(post, request.user)
            except serializers.ValidationError as exc:
                transaction.set_rollback(True)
                return Response(exc.detail, status=status.HTTP_400_BAD_REQUEST)
            if approved_now:
                approval.notify_approved(post, request.user, late=False)
            activity.record(post, activity.A.PUBLISH_NOW, request.user)
        return Response(self.get_serializer(post).data)

    @extend_schema(request=None, responses=PostSerializer)
    @action(detail=True, methods=["post"], url_path="stop-repeat")
    def stop_repeat(self, request, pk=None):
        """Stop repeating this post (and its next copy, if one is scheduled).
        Works on posts that already went out, which can't be edited."""
        from . import repeat

        post = self.get_object()
        if not repeat.stop_by_user(post, request.user):
            return Response({"detail": "This post doesn't repeat.", "code": "not_repeating"},
                            status=status.HTTP_409_CONFLICT)
        post.refresh_from_db()
        return Response(self.get_serializer(post).data)

    @extend_schema(request=inline_serializer("BulkCreateInput", {
        "account_ids": serializers.ListField(child=serializers.IntegerField()),
        "format": serializers.ChoiceField(choices=Post.Format.choices, default="feed"),
        "items": serializers.ListField(child=inline_serializer("BulkCreateItem", {
            "media_ids": serializers.ListField(child=serializers.IntegerField()),
            "caption": serializers.CharField(allow_blank=True, required=False),
            "media_alt": serializers.DictField(child=serializers.CharField(allow_blank=True), required=False),
        }), max_length=BULK_CREATE_MAX),
        "mode": serializers.ChoiceField(choices=["queue", "interval", "draft"],
                                        help_text="queue = next free queue slots; interval = start + every N hours"),
        "start": serializers.DateTimeField(required=False),
        "every_hours": serializers.IntegerField(required=False, min_value=1, max_value=24 * 30),
        "dry_run": serializers.BooleanField(required=False, default=False),
    }), responses=inline_serializer("BulkCreateResult", {
        "times": serializers.ListField(child=serializers.DateTimeField(allow_null=True)),
        "created": serializers.ListField(child=serializers.IntegerField()),
    }))
    @action(detail=False, methods=["post"], url_path="bulk-create")
    def bulk_create(self, request):
        """One post per item (usually one file each), all for the same accounts,
        spread over the next free queue slots or at a fixed interval. All or
        nothing: if any item is invalid, nothing is created and errors are
        listed per item. dry_run only returns the times."""
        from apps.slots.logic import next_free_slots

        d = request.data if isinstance(request.data, dict) else {}
        items = d.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= BULK_CREATE_MAX:
            return Response({"items": [f"1 to {BULK_CREATE_MAX} posts."]}, status=400)
        account_ids = d.get("account_ids") or []
        mode = d.get("mode")
        tenant = request.user.tenant
        if mode == "queue":
            times = next_free_slots(tenant, [i for i in account_ids if isinstance(i, int)], len(items))
            if len(times) < len(items):
                return Response({"detail": f"The posting queue only has {len(times)} free times in the next "
                                           f"8 weeks for {len(items)} posts. Add times in Settings or use an interval.",
                                 "code": "queue_full"}, status=400)
        elif mode == "interval":
            start = parse_datetime(str(d.get("start") or ""))
            every = d.get("every_hours")
            if start is None or timezone.is_naive(start):
                return Response({"start": ["A date and time with a time zone."]}, status=400)
            if not isinstance(every, int) or not 1 <= every <= 24 * 30:
                return Response({"every_hours": ["1 to 720 hours."]}, status=400)
            if start < timezone.now():
                return Response({"start": ["That time has passed."]}, status=400)
            times = [start + timedelta(hours=every * i) for i in range(len(items))]
        elif mode == "draft":
            times = [None] * len(items)
        else:
            return Response({"mode": ["queue, interval or draft."]}, status=400)
        if d.get("dry_run"):
            return Response({"times": times, "created": []})

        errors, created = {}, []
        with transaction.atomic():
            for i, (item, when) in enumerate(zip(items, times)):
                if not isinstance(item, dict):
                    errors[str(i)] = {"item": "An object."}
                    continue
                ser = PostSerializer(data={
                    "format": d.get("format", "feed"), "caption": item.get("caption", ""),
                    "account_ids": account_ids, "media_ids": item.get("media_ids") or [],
                    "media_alt": item.get("media_alt") or {},
                    "scheduled_at": when.isoformat() if when else None,
                }, context={**self.get_serializer_context(), "source": "bulk"})
                try:
                    if ser.is_valid():
                        with transaction.atomic():
                            created.append(ser.save().id)
                    else:
                        errors[str(i)] = ser.errors
                except serializers.ValidationError as exc:
                    errors[str(i)] = exc.detail
            if errors:
                transaction.set_rollback(True)
                return Response({"items": errors}, status=400)
        return Response({"times": times, "created": created}, status=201)

    def _approver_or_403(self, request):
        if not request.user.can_approve:
            return Response({"detail": "Only people who can approve posts can do this.",
                             "code": "not_approver"}, status=status.HTTP_403_FORBIDDEN)
        return None

    @extend_schema(request=inline_serializer("ApproveInput", {
        "note": serializers.CharField(required=False, allow_blank=True, max_length=1000),
    }), responses=PostSerializer)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        """Approve a post waiting for approval (or one rejected earlier). If its
        time has passed it goes out now."""
        if (denied := self._approver_or_403(request)) is not None:
            return denied
        post = self.get_object()
        if post.approval not in (Post.Approval.PENDING, Post.Approval.REJECTED) or not post.scheduled_at:
            return Response({"detail": "This post isn't waiting for approval.", "code": "not_pending"},
                            status=status.HTTP_409_CONFLICT)
        note = str(request.data.get("note") or "").strip()[:1000]
        with transaction.atomic():
            late = approval.approve(post, request.user, note)
            post.save(update_fields=["scheduled_at", "updated_at"])
            try:
                _apply_schedule(post)
            except serializers.ValidationError as exc:
                transaction.set_rollback(True)
                return Response(exc.detail, status=status.HTTP_400_BAD_REQUEST)
            approval.notify_approved(post, request.user, late)
        return Response(self.get_serializer(post).data)

    @extend_schema(request=inline_serializer("RejectInput", {
        "note": serializers.CharField(max_length=1000, help_text="What to change; the author sees it"),
    }), responses=PostSerializer)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        """Send a waiting post back to its author with a note."""
        if (denied := self._approver_or_403(request)) is not None:
            return denied
        post = self.get_object()
        if post.approval != Post.Approval.PENDING:
            return Response({"detail": "This post isn't waiting for approval.", "code": "not_pending"},
                            status=status.HTTP_409_CONFLICT)
        note = str(request.data.get("note") or "").strip()
        if not note:
            return Response({"note": ["Say what needs to change."]}, status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            approval.reject(post, request.user, note[:1000])
            post.save(update_fields=["approval", "approval_by", "approval_by_name", "approval_at",
                                     "approval_note", "updated_at"])
            approval.notify_rejected(post, request.user)
        return Response(self.get_serializer(post).data)


    @extend_schema(
        request=inline_serializer("BulkInput", {
            "action": serializers.ChoiceField(choices=["cancel", "delete"]),
            "ids": serializers.ListField(child=serializers.IntegerField(), max_length=100),
        }),
        responses=inline_serializer("BulkResult", {
            "done": serializers.ListField(child=serializers.IntegerField()),
            "skipped": serializers.DictField(child=serializers.CharField(), help_text="post id: reason"),
        }),
    )
    @action(detail=False, methods=["post"])
    def bulk(self, request):
        """Cancel or delete several posts. Each post is handled on its own: ones
        that can't be changed (publishing, published) are skipped with a reason."""
        act, ids = request.data.get("action"), request.data.get("ids")
        if act not in ("cancel", "delete"):
            raise serializers.ValidationError({"action": "cancel or delete."})
        if not isinstance(ids, list) or not ids or len(ids) > 100 or not all(isinstance(i, int) for i in ids):
            raise serializers.ValidationError({"ids": "1 to 100 post IDs."})
        posts = {p.id: p for p in Post.objects.for_tenant(request.user.tenant).filter(id__in=ids)}
        done, skipped = [], {}
        for pid in dict.fromkeys(ids):
            post = posts.get(pid)
            if post is None:
                skipped[str(pid)] = "Not found."
                continue
            with transaction.atomic():
                if act == "delete":
                    if post.targets.exclude(status__in=EDITABLE).exists():
                        skipped[str(pid)] = "Publishing or published; can't be deleted."
                        continue
                    from apps.audit.log import A, record

                    from . import repeat
                    repeat.before_delete(post, request.user)
                    record(post.tenant, A.POST_DELETED, request.user, post_id=post.id,
                           caption=(post.caption or "")[:100], source="bulk")
                    post.delete()
                else:
                    n = post.targets.filter(status__in=[S.SCHEDULED, S.QUEUED, S.DRAFT]).update(
                        status=S.CANCELLED, updated_at=timezone.now())
                    if not n:
                        skipped[str(pid)] = "Nothing left to cancel."
                        continue
                    activity.record(post, activity.A.CANCELLED, request.user, count=n)
            done.append(pid)
        return Response({"done": done, "skipped": skipped})

    @extend_schema(
        request=inline_serializer("BulkEditInput", {
            "ids": serializers.ListField(child=serializers.IntegerField(), max_length=100),
            "shift_minutes": serializers.IntegerField(required=False, help_text="move scheduled posts by this much (±)"),
            "add_text": serializers.CharField(required=False, max_length=500,
                                              help_text="appended to the caption (and to per-account captions)"),
            "add_account_ids": serializers.ListField(child=serializers.IntegerField(), required=False),
            "remove_account_ids": serializers.ListField(child=serializers.IntegerField(), required=False),
            "dry_run": serializers.BooleanField(required=False, default=False),
        }),
        responses=inline_serializer("BulkEditResult", {
            "done": serializers.ListField(child=serializers.IntegerField()),
            "skipped": serializers.DictField(child=serializers.CharField(), help_text="post id: reason"),
            "dry_run": serializers.BooleanField(),
        }),
    )
    @action(detail=False, methods=["post"], url_path="bulk-edit")
    def bulk_edit(self, request):
        """Change several posts the same way. Each one goes through the normal
        edit (checks, plan limits, approval, timeline); posts that can't take
        the change are skipped with the reason. dry_run checks without saving."""
        d = request.data
        ids = d.get("ids")
        if not isinstance(ids, list) or not ids or len(ids) > 100 or not all(isinstance(i, int) for i in ids):
            raise serializers.ValidationError({"ids": "1 to 100 post IDs."})
        shift = d.get("shift_minutes")
        if shift is not None and (not isinstance(shift, int) or isinstance(shift, bool) or abs(shift) > 366 * 24 * 60):
            raise serializers.ValidationError({"shift_minutes": "Whole minutes, up to a year either way."})
        text = (d.get("add_text") or "").strip()
        if len(text) > 500:
            raise serializers.ValidationError({"add_text": "Up to 500 characters."})
        add, remove = d.get("add_account_ids") or [], d.get("remove_account_ids") or []
        if not all(isinstance(i, int) for i in [*add, *remove]):
            raise serializers.ValidationError({"add_account_ids": "Account IDs."})
        if not (shift or text or add or remove):
            raise serializers.ValidationError({"detail": "Nothing to change."})
        dry = bool(d.get("dry_run"))
        posts = {p.id: p for p in Post.objects.for_tenant(request.user.tenant).filter(id__in=ids)}
        done, skipped = [], {}
        with transaction.atomic():
            for pid in dict.fromkeys(ids):
                post = posts.get(pid)
                if post is None:
                    skipped[str(pid)] = "Not found."
                    continue
                data: dict = {}
                if shift:
                    if not post.scheduled_at:
                        skipped[str(pid)] = "Not scheduled (a draft): no time to move."
                        continue
                    data["scheduled_at"] = post.scheduled_at + timezone.timedelta(minutes=shift)
                targets = list(post.targets.all())
                if text and text not in (post.caption or ""):
                    data["caption"] = f"{post.caption.rstrip()}\n\n{text}" if (post.caption or "").strip() else text
                    overrides = {str(t.account_id): f"{t.caption_override.rstrip()}\n\n{text}"
                                 for t in targets if t.caption_override.strip() and text not in t.caption_override}
                    if overrides:
                        data["target_captions"] = {**{str(t.account_id): t.caption_override for t in targets}, **overrides}
                if add or remove:
                    current = [t.account_id for t in targets]
                    new = [a for a in current if a not in remove] + [a for a in add if a not in current]
                    if not new:
                        skipped[str(pid)] = "That would leave the post with no accounts."
                        continue
                    if new == current:
                        skipped[str(pid)] = "Accounts already as asked."
                        continue
                    data["account_ids"] = new
                if not data:
                    skipped[str(pid)] = "Already has that text."
                    continue
                ser = PostSerializer(post, data=data, partial=True, context=self.get_serializer_context())
                try:
                    with transaction.atomic():
                        ser.is_valid(raise_exception=True)
                        ser.save()
                except serializers.ValidationError as exc:
                    skipped[str(pid)] = _first_error(exc.detail)
                    continue
                done.append(pid)
            if dry:
                transaction.set_rollback(True)
        return Response({"done": done, "skipped": skipped, "dry_run": dry})

    @extend_schema(
        request=inline_serializer("RetryInput", {
            "target_ids": serializers.ListField(child=serializers.IntegerField(), required=False,
                                                help_text="Only these failed targets; default all failed"),
        }),
        responses=PostSerializer,
    )
    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        """Send failed accounts again now, leaving the ones that worked alone."""
        from apps.publishing.tasks import publish_target

        post = self.get_object()
        wanted = request.data.get("target_ids") if isinstance(request.data, dict) else None
        with transaction.atomic():
            failed = post.targets.select_for_update().select_related("account").filter(status=S.FAILED)
            if wanted:
                if not isinstance(wanted, list) or not all(isinstance(i, int) for i in wanted):
                    return Response({"target_ids": "A list of target IDs."}, status=400)
                failed = failed.filter(id__in=wanted)
            failed = list(failed)
            if not failed:
                return Response({"detail": "Nothing failed to retry.", "code": "nothing_to_retry"},
                                status=status.HTTP_409_CONFLICT)
            errors = {}
            for t in failed:
                try:
                    get_adapter(t.account).validate(t)
                except PermanentError as exc:
                    errors[str(t.account_id)] = str(exc)
            if errors:
                return Response({"targets": errors}, status=status.HTTP_400_BAD_REQUEST)
            now = timezone.now()
            for t in failed:
                t.status, t.publish_at = S.QUEUED, now
                t.attempts, t.state, t.last_error, t.error_kind = 0, {}, "", ""
                t.save()
                transaction.on_commit(lambda tid=t.id: publish_target.delay(tid))
            activity.record(post, activity.A.RETRIED, request.user,
                            accounts=sorted(t.account.display_name or t.account.platform for t in failed))
        post.refresh_from_db()
        return Response(self.get_serializer(post).data)

    @extend_schema(request=None, responses=PostActivitySerializer(many=True))
    @action(detail=True, methods=["get"], pagination_class=None)
    def activity(self, request, pk=None):
        post = self.get_object()
        return Response(PostActivitySerializer(post.activity.all()[:200], many=True).data)


class BulkImportView(APIView):
    """Schedule many posts from a CSV. commit=false previews without saving."""

    parser_classes = [parsers.MultiPartParser]

    def get_throttles(self):
        return [TenantThrottle(), UploadThrottle()]

    @extend_schema(
        request=inline_serializer("BulkImportInput", {
            "file": serializers.FileField(),
            "timezone": serializers.CharField(required=False,
                                              help_text="IANA zone for times without an offset; default: the business time zone, else UTC"),
            "commit": serializers.BooleanField(default=False),
        }),
        responses=inline_serializer("BulkImportResult", {
            "committed": serializers.BooleanField(),
            "valid": serializers.IntegerField(),
            "invalid": serializers.IntegerField(),
            "rows": serializers.ListField(child=serializers.DictField()),
        }),
    )
    def post(self, request):
        f = request.FILES.get("file")
        if not f:
            raise serializers.ValidationError({"file": "Attach a CSV file."})
        commit = str(request.data.get("commit", "")).lower() in ("1", "true", "yes")
        rows = bulk.read_csv(f.read())
        tz = request.data.get("timezone") or request.user.tenant.timezone or "UTC"
        results = bulk.run(rows, request, tz, commit)
        valid = sum(r["ok"] for r in results)
        return Response({"committed": commit, "valid": valid,
                         "invalid": len(results) - valid, "rows": results})


MAX_SNIPPETS = 200


class SnippetSerializer(serializers.ModelSerializer):
    class Meta:
        model = Snippet
        fields = ["id", "kind", "name", "text", "created_by", "created_at", "updated_at"]
        read_only_fields = ["id", "created_by", "created_at", "updated_at"]

    def validate_name(self, v):
        v = v.strip()
        if not v:
            raise serializers.ValidationError("Give it a name.")
        return v

    def validate_text(self, v):
        if not v.strip():
            raise serializers.ValidationError("The text is empty.")
        return v

    def validate(self, attrs):
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        text = attrs.get("text", getattr(self.instance, "text", ""))
        if kind == Snippet.Kind.HASHTAGS:
            words = text.split()
            if any(not w.startswith("#") or len(w) < 2 for w in words):
                raise serializers.ValidationError({"text": "Hashtags only, each starting with #, separated by spaces."})
        return attrs


@extend_schema_view(list=extend_schema(parameters=[
    OpenApiParameter("kind", str, description="caption or hashtags"),
]))
class SnippetViewSet(viewsets.ModelViewSet):
    """Saved captions and hashtag groups for the composer."""

    serializer_class = SnippetSerializer
    queryset = Snippet.objects.none()
    pagination_class = None

    def get_queryset(self):
        qs = Snippet.objects.for_tenant(self.request.user.tenant)
        kind = self.request.query_params.get("kind")
        return qs.filter(kind=kind) if kind else qs

    def perform_create(self, serializer):
        tenant = self.request.user.tenant
        if Snippet.objects.for_tenant(tenant).count() >= MAX_SNIPPETS:
            raise serializers.ValidationError({"detail": f"You can keep up to {MAX_SNIPPETS} saved texts."})
        serializer.save(tenant=tenant, created_by=self.request.user.user_id)


MAX_TEMPLATES = 100


class PostTemplateSerializer(serializers.ModelSerializer):
    media = serializers.SerializerMethodField(help_text="The template's files that still exist, in order")

    class Meta:
        model = PostTemplate
        fields = ["id", "name", "format", "caption", "account_ids", "media_ids", "media_alt", "target_options",
                  "target_captions", "repeat_weeks", "media", "created_by", "created_at", "updated_at"]
        read_only_fields = ["id", "media", "created_by", "created_at", "updated_at"]
        extra_kwargs = {"repeat_weeks": {"min_value": 1, "max_value": 52}}

    account_ids = serializers.ListField(child=serializers.IntegerField(), required=False, max_length=50)
    media_ids = serializers.ListField(child=serializers.IntegerField(), required=False, max_length=20)
    media_alt = serializers.DictField(child=serializers.CharField(allow_blank=True, max_length=1000), required=False)
    target_options = serializers.DictField(child=serializers.DictField(), required=False)
    target_captions = serializers.DictField(child=serializers.CharField(allow_blank=True, max_length=5000),
                                            required=False)

    @extend_schema_field(MediaAssetSerializer(many=True))
    def get_media(self, obj):
        ids = [i for i in obj.media_ids if isinstance(i, int)]
        found = {a.id: a for a in MediaAsset.objects.filter(tenant_id=obj.tenant_id, id__in=ids)}
        return MediaAssetSerializer([found[i] for i in ids if i in found], many=True, context=self.context).data

    def validate_name(self, v):
        v = " ".join(v.split())
        if not v:
            raise serializers.ValidationError("Give the template a name.")
        return v

    def validate(self, attrs):
        tenant = self.context["request"].user.tenant
        accs = attrs.get("account_ids") or []
        if accs and SocialAccount.objects.for_tenant(tenant).filter(id__in=accs).count() != len(set(accs)):
            raise serializers.ValidationError({"account_ids": "Unknown account."})
        media = attrs.get("media_ids") or []
        if media and MediaAsset.objects.for_tenant(tenant).filter(id__in=media).count() != len(set(media)):
            raise serializers.ValidationError({"media_ids": "Unknown file."})
        if len(json.dumps(attrs.get("target_options") or {})) > 20_000:
            raise serializers.ValidationError({"target_options": "Too large."})
        return attrs


class PostTemplateViewSet(viewsets.ModelViewSet):
    """Reusable starting points for new posts."""

    serializer_class = PostTemplateSerializer
    queryset = PostTemplate.objects.none()
    pagination_class = None
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return PostTemplate.objects.for_tenant(self.request.user.tenant)

    def perform_create(self, serializer):
        tenant = self.request.user.tenant
        if PostTemplate.objects.for_tenant(tenant).count() >= MAX_TEMPLATES:
            raise serializers.ValidationError({"detail": f"You can keep up to {MAX_TEMPLATES} templates."})
        serializer.save(tenant=tenant, created_by=self.request.user.user_id)


MAX_NOTES = 500
MAX_NOTE_DAYS = 62


class CalendarNoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = CalendarNote
        fields = ["id", "title", "start_date", "end_date", "color", "created_by", "created_at"]
        read_only_fields = ["id", "created_by", "created_at"]
        extra_kwargs = {"end_date": {"required": False, "help_text": "inclusive; defaults to start_date"}}

    def validate_title(self, v):
        v = " ".join(v.split())
        if not v:
            raise serializers.ValidationError("Give the note a title.")
        return v

    def validate(self, attrs):
        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None)) or start
        if start and end < start:
            raise serializers.ValidationError({"end_date": "The end can't be before the start."})
        if start and (end - start).days >= MAX_NOTE_DAYS:
            raise serializers.ValidationError({"end_date": f"A note can cover up to {MAX_NOTE_DAYS} days."})
        attrs["end_date"] = end
        return attrs


@extend_schema_view(list=extend_schema(parameters=[
    OpenApiParameter("from", OpenApiTypes.DATE, description="notes ending on or after this day"),
    OpenApiParameter("to", OpenApiTypes.DATE, description="notes starting on or before this day"),
]))
class CalendarNoteViewSet(viewsets.ModelViewSet):
    """Labels on calendar days (holidays, campaigns, launches)."""

    serializer_class = CalendarNoteSerializer
    queryset = CalendarNote.objects.none()
    pagination_class = None
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        qs = CalendarNote.objects.for_tenant(self.request.user.tenant)
        p = self.request.query_params
        try:
            if p.get("from"):
                qs = qs.filter(end_date__gte=date.fromisoformat(p["from"]))
            if p.get("to"):
                qs = qs.filter(start_date__lte=date.fromisoformat(p["to"]))
        except ValueError:
            raise serializers.ValidationError("Use YYYY-MM-DD for from/to.")
        return qs

    def perform_create(self, serializer):
        tenant = self.request.user.tenant
        if CalendarNote.objects.for_tenant(tenant).count() >= MAX_NOTES:
            raise serializers.ValidationError({"detail": f"You can keep up to {MAX_NOTES} calendar notes."})
        serializer.save(tenant=tenant, created_by=self.request.user.user_id)


PROBLEM_DAYS = 30
PROBLEM_LIMIT = 200


def error_kind_of(t: PostTarget) -> str:
    """The stored kind, or a best guess from the message for targets that
    failed before kinds were recorded."""
    if t.error_kind:
        return t.error_kind
    e = (t.last_error or "").lower()
    if "reconnect" in e or e.startswith("auth error"):
        return PostTarget.ErrorKind.ACCOUNT
    if e.startswith("gave up after"):
        return PostTarget.ErrorKind.GAVE_UP
    if e.startswith("worker stopped mid-publish"):
        return PostTarget.ErrorKind.UNCERTAIN
    if e.startswith("internal error"):
        return PostTarget.ErrorKind.INTERNAL
    return PostTarget.ErrorKind.CONTENT


class ProblemsView(APIView):
    """Every account a post failed on recently, newest first, with the kind
    of problem so the UI can explain the fix."""

    @extend_schema(parameters=[OpenApiParameter("days", int, description=f"default {PROBLEM_DAYS}, max 90")],
                   responses=inline_serializer("Problems", {
                       "items": serializers.ListField(child=inline_serializer("Problem", {
                           "target_id": serializers.IntegerField(), "post_id": serializers.IntegerField(),
                           "caption_preview": serializers.CharField(), "format": serializers.CharField(),
                           "platform": serializers.CharField(), "account_id": serializers.IntegerField(),
                           "account_name": serializers.CharField(), "account_status": serializers.CharField(),
                           "kind": serializers.ChoiceField(choices=[k for k in PostTarget.ErrorKind.values if k]),
                           "error": serializers.CharField(), "failed_at": serializers.DateTimeField(),
                           "scheduled_at": serializers.DateTimeField(allow_null=True),
                       })),
                       "counts": serializers.DictField(child=serializers.IntegerField(), help_text="per kind"),
                       "truncated": serializers.BooleanField(),
                   }))
    def get(self, request):
        try:
            days = min(max(int(request.query_params.get("days", PROBLEM_DAYS)), 1), 90)
        except ValueError:
            days = PROBLEM_DAYS
        since = timezone.now() - timedelta(days=days)
        qs = (PostTarget.objects.select_related("post", "account")
              .filter(post__tenant=request.user.tenant, status=PostTarget.Status.FAILED, updated_at__gte=since)
              .order_by("-updated_at"))
        rows = list(qs[:PROBLEM_LIMIT + 1])
        items, counts = [], {}
        for t in rows[:PROBLEM_LIMIT]:
            kind = error_kind_of(t)
            counts[kind] = counts.get(kind, 0) + 1
            items.append({
                "target_id": t.id, "post_id": t.post_id, "caption_preview": (t.raw_caption or "")[:140],
                "format": t.post.format, "platform": t.account.platform, "account_id": t.account_id,
                "account_name": t.account.display_name, "account_status": t.account.status, "kind": kind,
                "error": t.last_error, "failed_at": t.updated_at, "scheduled_at": t.post.scheduled_at,
            })
        return Response({"items": items, "counts": counts, "truncated": len(rows) > PROBLEM_LIMIT})


ATTENTION_DAYS = 7


class AttentionView(APIView):
    """What needs a person: recent failures and accounts that must reconnect."""

    @extend_schema(responses=inline_serializer("Attention", {
        "failed_posts": serializers.IntegerField(help_text=f"posts with a failed account in the last {ATTENTION_DAYS} days"),
        "reconnect": serializers.ListField(child=serializers.DictField(), help_text="accounts needing reconnect"),
        "approvals": serializers.IntegerField(help_text="posts waiting for approval (0 for people who can't approve)"),
        "rejected": serializers.IntegerField(help_text="this user's posts sent back, last 7 days"),
        "comments_open": serializers.IntegerField(help_text="unanswered comments in the inbox (0 when it's off)"),
        "limits": serializers.ListField(child=inline_serializer("LimitWarning", {
            "key": serializers.ChoiceField(choices=["accounts", "posts_per_month", "ai_captions_per_month"]),
            "used": serializers.IntegerField(), "limit": serializers.IntegerField(),
            "level": serializers.ChoiceField(choices=["near", "full"]),
            "period": serializers.CharField(help_text='"YYYY-MM" (UTC) for monthly limits, "" for accounts'),
        }), help_text="plan limits at 80% or more; not counted in total"),
        "total": serializers.IntegerField(),
    }))
    def get(self, request):
        tenant = request.user.tenant
        since = timezone.now() - timezone.timedelta(days=ATTENTION_DAYS)
        failed = (PostTarget.objects.filter(post__tenant=tenant, status=S.FAILED, updated_at__gte=since)
                  .values("post_id").distinct().count())
        reconnect = list(SocialAccount.objects.for_tenant(tenant)
                         .filter(status=SocialAccount.Status.NEEDS_REAUTH)
                         .order_by("platform", "display_name")
                         .values("id", "platform", "display_name"))
        user = request.user
        approvals = (Post.objects.for_tenant(tenant).filter(approval=Post.Approval.PENDING).count()
                     if user.can_approve else 0)
        rejected = Post.objects.for_tenant(tenant).filter(
            approval=Post.Approval.REJECTED, created_by=user.user_id, approval_at__gte=since).count()
        comments_open = 0
        if settings.COMMENTS_INBOX:
            from apps.comments.models import Comment
            comments_open = Comment.objects.for_tenant(tenant).filter(state=Comment.State.OPEN, from_us=False).count()
        return Response({"failed_posts": failed, "reconnect": reconnect, "approvals": approvals,
                         "rejected": rejected, "comments_open": comments_open,
                         "limits": limit_warnings(tenant),
                         "total": failed + len(reconnect) + approvals + rejected})
