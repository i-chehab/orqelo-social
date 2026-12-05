"""Per-post activity log: who did what to a post, and when.

Actors are Orqelo user IDs; an empty actor means the system (publisher,
dispatcher). Recording never breaks the caller: errors are logged and dropped.
"""

import logging

from django.db import transaction

from .models import Post, PostActivity, PostTarget

log = logging.getLogger(__name__)

A = PostActivity.Action


def record(post: Post, action: str, user=None, target: PostTarget | None = None,
           **detail) -> None:
    """user: the request's OrqeloPrincipal, or None for the system."""
    try:
        with transaction.atomic():  # savepoint, so a failure can't poison the caller's transaction
            PostActivity.objects.create(
                post=post,
                action=action,
                actor=getattr(user, "user_id", "") or "",
                actor_name=getattr(user, "user_name", "") or "",
                account_name=target.account.display_name if target else "",
                platform=target.account.platform if target else "",
                detail={k: v for k, v in detail.items() if v not in (None, "", [], {})},
            )
    except Exception:
        log.exception("Could not record %s activity for post %s", action, post.pk)


def snapshot(post: Post) -> dict:
    """The parts of a post a user can change, for diffing before/after an edit."""
    targets = list(post.targets.select_related("account"))
    return {
        "caption": post.caption,
        "format": post.format,
        "scheduled_at": post.scheduled_at,
        "media": list(post.postmedia_set.values_list("asset_id", flat=True)),
        "alt": dict(post.postmedia_set.values_list("asset_id", "alt_text")),
        "accounts": {t.account_id: t.account.display_name for t in targets},
        "captions": {t.account_id: t.caption_override for t in targets},
        "options": {t.account_id: t.options for t in targets},
        "repeat": (post.repeat_weeks, post.repeat_until),
    }


def diff(before: dict, after: dict) -> dict:
    """Describe an edit. Returns {} when nothing changed."""
    changes = [k for k in ("caption", "format", "media") if before[k] != after[k]]
    if before["alt"] != after["alt"] and before["media"] == after["media"]:
        changes.append("alt_text")
    shared = before["accounts"].keys() & after["accounts"].keys()
    if any(before["captions"][i] != after["captions"][i] for i in shared):
        changes.append("account_captions")
    if any(before["options"][i] != after["options"][i] for i in shared):
        changes.append("options")
    if before.get("repeat") != after.get("repeat"):
        changes.append("repeat")
    added = sorted(n for i, n in after["accounts"].items() if i not in before["accounts"])
    removed = sorted(n for i, n in before["accounts"].items() if i not in after["accounts"])
    out = {"changes": changes, "added": added, "removed": removed}
    if before["scheduled_at"] != after["scheduled_at"]:
        if after["scheduled_at"] is None:
            out["schedule"] = "draft"
        else:
            out["schedule"] = "rescheduled" if before["scheduled_at"] else "scheduled"
        out["scheduled_at"] = after["scheduled_at"].isoformat() if after["scheduled_at"] else None
    return {k: v for k, v in out.items() if v not in ([], None)} if (
        changes or added or removed or "schedule" in out) else {}
