from celery import shared_task
from django.conf import settings

from . import sync


@shared_task
def sync_comments() -> dict:
    if not settings.COMMENTS_INBOX:
        return {}
    return sync.sync_all()
