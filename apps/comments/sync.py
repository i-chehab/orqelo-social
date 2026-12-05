import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import SocialAccount
from apps.posts.models import PostTarget
from apps.publishing.adapters.base import AuthError, PermanentError, RetryableError

from . import platforms
from .models import Comment

log = logging.getLogger(__name__)
WINDOW_DAYS = 14


def targets_to_sync(tenant=None):
    qs = PostTarget.objects.select_related("account", "post").filter(
        status=PostTarget.Status.PUBLISHED, account__platform__in=platforms.SUPPORTED,
        account__status=SocialAccount.Status.ACTIVE, post__tenant__is_active=True,
        published_at__gte=timezone.now() - timedelta(days=WINDOW_DAYS),
    ).exclude(external_post_id="")
    return qs.filter(post__tenant=tenant) if tenant else qs


def sync_target(target) -> int:
    """Fetch one post's comments; returns how many are new."""
    fetched = platforms.FETCH[target.account.platform](target)
    new = 0
    with transaction.atomic():
        known = set(Comment.objects.filter(target=target).values_list("external_id", flat=True))
        for f in fetched:
            if f.external_id in known:
                continue
            Comment.objects.create(
                tenant=target.post.tenant, target=target, external_id=f.external_id,
                parent_external_id=f.parent_external_id, author_name=f.author_name[:200], text=f.text,
                commented_at=f.commented_at, from_us=f.from_us,
                state=Comment.State.DONE if f.from_us else Comment.State.OPEN,
            )
            new += 1
    return new


def sync_all(tenant=None) -> dict:
    stats = {"targets": 0, "new": 0, "errors": 0}
    for t in targets_to_sync(tenant)[:2000]:
        stats["targets"] += 1
        try:
            stats["new"] += sync_target(t)
        except (AuthError, PermanentError, RetryableError) as exc:
            stats["errors"] += 1
            log.info("Comments sync skipped target %s: %s", t.id, exc)
        except Exception:
            stats["errors"] += 1
            log.exception("Comments sync crashed on target %s", t.id)
    return stats
