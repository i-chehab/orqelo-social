import uuid

from django.db import models

from apps.tenants.models import Tenant


class BioPage(models.Model):
    """A public "link in bio" page: studio.<domain>/l/<slug>/."""

    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE, related_name="bio_page")
    enabled = models.BooleanField(default=False)
    slug = models.SlugField(max_length=40, unique=True)
    title = models.CharField(max_length=80)
    bio = models.CharField(max_length=300, blank=True)
    language = models.CharField(max_length=2, default="en")  # en / ar: direction and labels
    avatar_url = models.URLField(max_length=500, blank=True)  # a file from the media library
    # [{"id": "<uuid hex>", "title": "...", "url": "https://..."}], shown in order
    links = models.JSONField(default=list, blank=True)
    show_recent_posts = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    @staticmethod
    def new_link_id() -> str:
        return uuid.uuid4().hex[:12]


class BioClick(models.Model):
    """Clicks per link per day (no visitor data is kept)."""

    page = models.ForeignKey(BioPage, on_delete=models.CASCADE, related_name="clicks")
    link_id = models.CharField(max_length=40)  # a link's id, or "post:<target id>"
    day = models.DateField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["page", "link_id", "day"], name="uniq_bio_click_day")]
