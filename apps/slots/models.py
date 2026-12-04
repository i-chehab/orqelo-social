from django.db import models

from apps.tenants.models import Tenant


class QueueSlot(models.Model):
    """A weekly posting time for the workspace, e.g. Monday 18:00 Asia/Beirut.

    "Add to queue" schedules a post at the next slot that none of the post's
    accounts is already using.
    """

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="queue_slots")
    weekday = models.PositiveSmallIntegerField()  # 0 = Monday … 6 = Sunday
    time = models.TimeField()
    timezone = models.CharField(max_length=64, default="UTC")  # IANA name

    class Meta:
        ordering = ["weekday", "time"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "weekday", "time"], name="uniq_slot"),
            models.CheckConstraint(condition=models.Q(weekday__lte=6), name="slot_weekday_range"),
        ]
