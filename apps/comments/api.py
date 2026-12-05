from django.conf import settings
from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.posts.api import PostPagination
from apps.publishing.adapters.base import AuthError, PermanentError, RetryableError

from . import platforms, sync
from .models import Comment

MAX_REPLY = 2000


class CommentSerializer(serializers.ModelSerializer):
    post_id = serializers.IntegerField(source="target.post_id", read_only=True)
    platform = serializers.CharField(source="target.account.platform", read_only=True)
    account_name = serializers.CharField(source="target.account.display_name", read_only=True)
    post_url = serializers.CharField(source="target.external_url", read_only=True)
    caption_preview = serializers.SerializerMethodField()
    replies = serializers.SerializerMethodField(help_text="Replies sent from here")

    class Meta:
        model = Comment
        fields = ["id", "post_id", "platform", "account_name", "post_url", "caption_preview", "author_name",
                  "text", "commented_at", "state", "handled_by_name", "handled_at", "replies"]

    def get_caption_preview(self, obj) -> str:
        return (obj.target.raw_caption or "")[:120]

    def get_replies(self, obj) -> list[dict]:
        mine = getattr(obj, "_replies", None)
        if mine is None:
            mine = Comment.objects.filter(target_id=obj.target_id, parent_external_id=obj.external_id, from_us=True)
        return [{"text": r.text, "at": r.commented_at, "by": r.handled_by_name} for r in mine]


def _off():
    return Response({"detail": "The comments inbox isn't turned on for this server.", "code": "comments_off"},
                    status=status.HTTP_409_CONFLICT)


@extend_schema(parameters=[
    OpenApiParameter("state", str, enum=["open", "replied", "done", "all"], description="default open"),
    OpenApiParameter("platform", str, enum=list(platforms.SUPPORTED)),
])
class CommentViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Comments on the workspace's published posts (Facebook, Instagram, YouTube)."""

    serializer_class = CommentSerializer
    queryset = Comment.objects.none()
    pagination_class = PostPagination

    def list(self, request, *args, **kwargs):
        if not settings.COMMENTS_INBOX:
            return _off()
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        qs = (Comment.objects.for_tenant(self.request.user.tenant).filter(from_us=False)
              .select_related("target__account", "target__post"))
        if self.action != "list":
            return qs
        p = self.request.query_params
        state = p.get("state", "open")
        if state in Comment.State.values:
            qs = qs.filter(state=state)
        if p.get("platform") in platforms.SUPPORTED:
            qs = qs.filter(target__account__platform=p["platform"])
        return qs

    def paginate_queryset(self, queryset):
        page = super().paginate_queryset(queryset)
        if page:  # one query for the replies shown with this page
            keys = {(c.target_id, c.external_id) for c in page}
            mine: dict = {}
            for r in Comment.objects.filter(target_id__in={k[0] for k in keys}, from_us=True).exclude(parent_external_id=""):
                mine.setdefault((r.target_id, r.parent_external_id), []).append(r)
            for c in page:
                c._replies = mine.get((c.target_id, c.external_id), [])
        return page

    @extend_schema(request=inline_serializer("CommentReply", {"text": serializers.CharField(max_length=MAX_REPLY)}),
                   responses=CommentSerializer)
    @action(detail=True, methods=["post"])
    def reply(self, request, pk=None):
        """Reply on the platform as the connected account."""
        if not settings.COMMENTS_INBOX:
            return _off()
        comment = self.get_object()
        text = str(request.data.get("text") or "").strip()
        if not text:
            return Response({"text": ["Write a reply."]}, status=400)
        if len(text) > MAX_REPLY:
            return Response({"text": [f"Up to {MAX_REPLY} characters."]}, status=400)
        try:
            reply_id = platforms.REPLY[comment.target.account.platform](comment, text)
        except AuthError:
            return Response({"detail": "The account needs reconnecting before you can reply.", "code": "reconnect"},
                            status=status.HTTP_409_CONFLICT)
        except (PermanentError, RetryableError) as exc:
            return Response({"detail": f"The platform didn't accept the reply: {exc}", "code": "platform_error"},
                            status=status.HTTP_502_BAD_GATEWAY)
        now = timezone.now()
        name = getattr(request.user, "user_name", "") or ""
        with transaction.atomic():
            Comment.objects.get_or_create(
                target=comment.target, external_id=reply_id,
                defaults={"tenant": comment.tenant, "parent_external_id": comment.external_id, "text": text,
                          "commented_at": now, "from_us": True, "state": Comment.State.DONE,
                          "author_name": comment.target.account.display_name, "handled_by_name": name})
            comment.state, comment.handled_by_name, comment.handled_at = Comment.State.REPLIED, name, now
            comment.save(update_fields=["state", "handled_by_name", "handled_at"])
        return Response(self.get_serializer(comment).data)

    @extend_schema(request=inline_serializer("CommentState", {
        "state": serializers.ChoiceField(choices=["open", "done"])}), responses=CommentSerializer)
    @action(detail=True, methods=["post"])
    def mark(self, request, pk=None):
        """Mark handled without replying, or open it again."""
        comment = self.get_object()
        new = request.data.get("state")
        if new not in ("open", "done"):
            return Response({"state": ["open or done."]}, status=400)
        comment.state = new
        comment.handled_by_name = getattr(request.user, "user_name", "") if new == "done" else ""
        comment.handled_at = timezone.now() if new == "done" else None
        comment.save(update_fields=["state", "handled_by_name", "handled_at"])
        return Response(self.get_serializer(comment).data)

    @extend_schema(request=None, responses=inline_serializer("CommentSync", {
        "targets": serializers.IntegerField(), "new": serializers.IntegerField(), "errors": serializers.IntegerField()}))
    @action(detail=False, methods=["post"])
    def refresh(self, request):
        """Fetch new comments for this workspace now (otherwise every 30 minutes)."""
        if not settings.COMMENTS_INBOX:
            return _off()
        return Response(sync.sync_all(request.user.tenant))
