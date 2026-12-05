from celery import shared_task

from .logic import sweep


@shared_task
def plan_sweep() -> dict:
    return sweep()
