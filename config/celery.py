import logging
import os

from celery import Celery
from celery.signals import worker_ready

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("orqelo_social")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


def broker_eviction_policy(url: str) -> str | None:
    """maxmemory-policy of the broker Redis, or None if it can't be read."""
    try:
        import redis

        return redis.Redis.from_url(url, socket_timeout=3).config_get("maxmemory-policy").get(
            "maxmemory-policy")
    except Exception:  # CONFIG may be disabled on managed Redis
        return None


@worker_ready.connect
def warn_if_broker_evicts(**_):
    from django.conf import settings

    policy = broker_eviction_policy(settings.CELERY_BROKER_URL)
    if policy and policy != "noeviction":
        logging.getLogger(__name__).warning(
            "Broker Redis uses maxmemory-policy=%s; queued posts can be dropped under memory "
            "pressure. Use a Redis of its own with noeviction.", policy)
