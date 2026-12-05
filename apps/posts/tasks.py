import logging

from celery import shared_task

from . import repeat

log = logging.getLogger(__name__)


@shared_task
def spawn_repeats() -> int:
    """Schedule the next copy of every repeating post that has gone out."""
    made = 0
    for post_id in list(repeat.due().values_list("id", flat=True)[:500]):
        try:
            if repeat.spawn(post_id):
                made += 1
        except Exception:  # one bad post must not stop the others
            log.exception("Couldn't repeat post %s", post_id)
    return made
