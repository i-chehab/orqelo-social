from django.db import models


class Tenant(models.Model):
    """A workspace. Either a mirror of an Orqelo tenant (created on its first
    request) or one made by signing up to Social Studio directly."""

    class Source(models.TextChoices):
        ORQELO = "orqelo"
        STUDIO = "studio"

    external_id = models.CharField(max_length=64, unique=True)  # Orqelo tenant ID, or "ws_<hex>"
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.ORQELO)
    name = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)
    # Plan limits sent by Orqelo in the JWT "limits" claim; a missing key means
    # unlimited. Keys: accounts, posts_per_month, ai_captions_per_month.
    limits = models.JSONField(default=dict, blank=True)
    # The business's IANA time zone, from Orqelo's "tz" claim; "" = unknown
    # (the UI then uses the browser's).
    timezone = models.CharField(max_length=64, blank=True)
    # Posts scheduled by people without social_studio:approve wait for an
    # approver before they go out. Only works when Orqelo sends the perms claim.
    require_approval = models.BooleanField(default=False)
    # Link tracking (apps/posts/utm.py): on when there's at least one domain.
    utm_domains = models.JSONField(default=list, blank=True)
    utm_campaign = models.CharField(max_length=80, blank=True)
    # Make a PDF report on the 1st of each month for the month before ("" = off).
    monthly_report_language = models.CharField(max_length=2, blank=True)
    # Holidays and seasons shown on the calendar (see frontend lib/seasons.ts):
    # "islamic", "shopping", or a country code ("lb", "ae", ...). Empty = none.
    calendar_seasons = models.JSONField(default=list, blank=True)
    # Studio workspaces: free trial end (plans come later).
    trial_ends_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name or self.external_id

    def limit(self, key: str) -> int | None:
        value = (self.limits or {}).get(key)
        return int(value) if isinstance(value, (int, float)) and value >= 0 else None


class TenantScopedQuerySet(models.QuerySet):
    def for_tenant(self, tenant):
        return self.filter(tenant=tenant)


class LimitAlert(models.Model):
    """A limit warning already sent to Orqelo, so each one goes out once.
    period is "YYYY-MM" for monthly limits and "" for accounts."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="limit_alerts")
    key = models.CharField(max_length=40)
    period = models.CharField(max_length=7, blank=True)
    level = models.CharField(max_length=4)  # near | full
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "key", "period", "level"],
                                               name="one_limit_alert")]
