from django.contrib.postgres.indexes import GinIndex
from django.db import models

from apps.accounts.models import SocialAccount
from apps.tenants.models import Tenant, TenantScopedQuerySet


class MediaAsset(models.Model):
    class Kind(models.TextChoices):
        IMAGE = "image"
        VIDEO = "video"

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="media")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    storage_key = models.CharField(max_length=500)
    original_name = models.CharField(max_length=255, blank=True)  # file name as uploaded
    public_url = models.URLField(max_length=1000)
    mime_type = models.CharField(max_length=100)
    size_bytes = models.BigIntegerField(default=0)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    duration_seconds = models.FloatField(null=True, blank=True)
    # Labels for finding files again ("menu", "ramadan 2027"); see media_tags.normalize.
    tags = models.JSONField(default=list, blank=True)
    # Videos: a small JPEG frame (made in the browser, stored in the bucket).
    thumbnail_key = models.CharField(max_length=300, blank=True)
    thumbnail_url = models.URLField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantScopedQuerySet.as_manager()

    class Meta:
        indexes = [GinIndex(fields=["tags"], name="media_tags_gin")]


class Post(models.Model):
    """What the user wrote once. Each target account gets a PostTarget."""

    class Format(models.TextChoices):
        FEED = "feed"          # image/text/video post
        CAROUSEL = "carousel"
        REEL = "reel"          # IG reel / YouTube Short / TikTok video
        STORY = "story"

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="posts")
    created_by = models.CharField(max_length=64)  # Orqelo user ID
    created_by_name = models.CharField(max_length=150, blank=True)  # from the token, at the time
    format = models.CharField(max_length=20, choices=Format.choices, default=Format.FEED)
    caption = models.TextField(blank=True)
    media = models.ManyToManyField(MediaAsset, through="PostMedia", blank=True)
    scheduled_at = models.DateTimeField(null=True, blank=True)  # null = draft

    class Approval(models.TextChoices):
        NONE = "", "Not needed"
        PENDING = "pending"    # scheduled by someone who can't approve; targets stay drafts
        APPROVED = "approved"
        REJECTED = "rejected"  # approval_note says why; the author edits and saves to resubmit

    approval = models.CharField(max_length=10, choices=Approval.choices, blank=True, default="",
                                db_index=True)
    approval_by = models.CharField(max_length=64, blank=True)       # approver's Orqelo user ID
    approval_by_name = models.CharField(max_length=150, blank=True)
    approval_at = models.DateTimeField(null=True, blank=True)
    approval_note = models.CharField(max_length=1000, blank=True)
    # Evergreen: after this post has gone out, a copy is scheduled the same
    # weekday and time (business time zone) this many weeks later, until
    # repeat_until (a date in the business time zone). Copies carry it on.
    repeat_weeks = models.PositiveSmallIntegerField(null=True, blank=True)
    repeat_until = models.DateField(null=True, blank=True)
    repeated_from = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="repeats")
    # utm_campaign for this post's links (blank = the workspace default).
    utm_campaign = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantScopedQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]


class PostMedia(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE)
    asset = models.ForeignKey(MediaAsset, on_delete=models.PROTECT)
    position = models.PositiveSmallIntegerField(default=0)
    # Describes the image for screen readers; sent where the platform takes it.
    alt_text = models.CharField(max_length=1000, blank=True)

    class Meta:
        ordering = ["position"]
        unique_together = [("post", "position")]


class PostTarget(models.Model):
    """One post going to one account. This is the unit that gets published."""

    class Status(models.TextChoices):
        DRAFT = "draft"
        SCHEDULED = "scheduled"
        QUEUED = "queued"          # picked up by dispatcher
        PUBLISHING = "publishing"  # a worker is calling the platform right now
        PROCESSING = "processing"  # platform is processing (e.g. IG video container)
        PUBLISHED = "published"
        IN_INBOX = "in_inbox"      # sent as a draft; the user finishes posting in the app (TikTok)
        FAILED = "failed"
        CANCELLED = "cancelled"

    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="targets")
    account = models.ForeignKey(SocialAccount, on_delete=models.CASCADE, related_name="targets")
    caption_override = models.TextField(blank=True)

    class ErrorKind(models.TextChoices):
        """Why a target failed, so people get the right fix (Problems page)."""
        NONE = ""
        ACCOUNT = "account"      # token expired / account needs reconnecting
        CONTENT = "content"      # the platform refused this post as it is: edit it
        GAVE_UP = "gave_up"      # platform kept erroring; retrying later usually works
        UNCERTAIN = "uncertain"  # stopped mid-publish: it may already be live
        INTERNAL = "internal"    # a bug on our side

    error_kind = models.CharField(max_length=10, choices=ErrorKind.choices, blank=True, default="")
    options = models.JSONField(default=dict, blank=True)  # e.g. {"privacy": "public"}
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    publish_at = models.DateTimeField(null=True, blank=True, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    state = models.JSONField(default=dict, blank=True)  # adapter resume data (container IDs)
    external_post_id = models.CharField(max_length=200, blank=True)
    external_url = models.URLField(max_length=1000, blank=True)
    last_error = models.TextField(blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["post", "account"], name="uniq_target_per_account")
        ]
        indexes = [models.Index(fields=["status", "publish_at"])]

    @property
    def raw_caption(self):
        return self.caption_override or self.post.caption

    @property
    def caption(self):
        """What gets published: the caption with tracking tags added to links
        to the workspace's own sites (apps/posts/utm.py)."""
        from . import utm
        return utm.for_target(self, self.raw_caption)

    @property
    def link(self) -> str:
        """The link option (Facebook/LinkedIn), with tracking tags if it's ours."""
        from . import utm
        return utm.link_for_target(self, (self.options or {}).get("link") or "")


class PostActivity(models.Model):
    """Who did what to a post, and when. Shown as a timeline in the post drawer."""

    class Action(models.TextChoices):
        CREATED = "created"          # detail: scheduled_at?, source? ("csv")
        EDITED = "edited"            # detail: changes, added, removed, schedule? (scheduled /
        #                              rescheduled / draft), scheduled_at?
        PUBLISH_NOW = "publish_now"
        RETRIED = "retried"          # detail: accounts (names)
        CANCELLED = "cancelled"      # detail: count
        PUBLISHED = "published"      # per account; detail: url?
        IN_INBOX = "in_inbox"        # per account (TikTok inbox)
        FAILED = "failed"            # per account; detail: error
        SUBMITTED = "submitted"      # sent for approval; detail: scheduled_at
        APPROVED = "approved"        # detail: note?, late? (time had passed: goes out now)
        REJECTED = "rejected"        # detail: note
        REPEATED = "repeated"        # on the original; detail: post_id, scheduled_at
        REPEAT_STOPPED = "repeat_stopped"  # detail: reason (user/until/limit/accounts/invalid), message?

    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="activity")
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor = models.CharField(max_length=64, blank=True)  # Orqelo user ID; "" = system
    actor_name = models.CharField(max_length=150, blank=True)  # from the token, at the time
    action = models.CharField(max_length=20, choices=Action.choices)
    account_name = models.CharField(max_length=255, blank=True)  # copied, survives disconnect
    platform = models.CharField(max_length=20, blank=True)
    detail = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-at", "-id"]


class PublishAttempt(models.Model):
    """Audit log of every call to a platform."""

    target = models.ForeignKey(PostTarget, on_delete=models.CASCADE, related_name="log")
    started_at = models.DateTimeField(auto_now_add=True)
    outcome = models.CharField(max_length=20)  # published / processing / retry / failed
    detail = models.TextField(blank=True)

    class Meta:
        ordering = ["-started_at"]


class Snippet(models.Model):
    """Reusable text: a saved caption or a group of hashtags."""

    class Kind(models.TextChoices):
        CAPTION = "caption"
        HASHTAGS = "hashtags"

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="snippets")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    name = models.CharField(max_length=80)
    text = models.TextField(max_length=5000)
    created_by = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantScopedQuerySet.as_manager()

    class Meta:
        ordering = ["kind", "name"]


class CalendarNote(models.Model):
    """A label on calendar days: "Ramadan", "Summer sale", "Launch week"."""

    class Color(models.TextChoices):
        GRAY = "gray"
        BLUE = "blue"
        GREEN = "green"
        AMBER = "amber"
        RED = "red"
        PURPLE = "purple"

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="calendar_notes")
    title = models.CharField(max_length=80)
    start_date = models.DateField()
    end_date = models.DateField()  # inclusive; same as start_date for one day
    color = models.CharField(max_length=10, choices=Color.choices, default=Color.BLUE)
    created_by = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantScopedQuerySet.as_manager()

    class Meta:
        ordering = ["start_date", "end_date", "id"]
        indexes = [models.Index(fields=["tenant", "start_date", "end_date"])]


class PostTemplate(models.Model):
    """A starting point for new posts: text, media, accounts and options.
    Accounts and files that are gone by the time it's used are skipped."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="post_templates")
    name = models.CharField(max_length=80)
    format = models.CharField(max_length=10, choices=Post.Format.choices, default=Post.Format.FEED)
    caption = models.TextField(blank=True, max_length=5000)
    account_ids = models.JSONField(default=list, blank=True)
    media_ids = models.JSONField(default=list, blank=True)
    media_alt = models.JSONField(default=dict, blank=True)        # {"<media id>": "alt"}
    target_options = models.JSONField(default=dict, blank=True)   # {"<account id>": {...}}
    target_captions = models.JSONField(default=dict, blank=True)  # {"<account id>": "caption"}
    repeat_weeks = models.PositiveSmallIntegerField(null=True, blank=True)
    created_by = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantScopedQuerySet.as_manager()

    class Meta:
        ordering = ["name", "id"]


class PendingUpload(models.Model):
    """A presigned direct upload not completed yet; expired ones are deleted
    from the bucket by the media cleanup task."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="pending_uploads")
    storage_key = models.CharField(max_length=300, unique=True)
    content_type = models.CharField(max_length=100)
    size_bytes = models.BigIntegerField()
    original_name = models.CharField(max_length=255, blank=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
