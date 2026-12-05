"""Approval before publishing.

When a tenant turns on require_approval, a post scheduled by someone without
social_studio:approve is saved with approval=pending and its targets stay
drafts, so the dispatcher never sees them. An approver approves (targets get
scheduled; if the time already passed, it goes out now) or rejects with a note
(the author edits and saves again to resubmit). An approver's own posts and
edits never wait. Editing an approved post as a non-approver sends it back for
approval, so approval can't be bypassed by editing after the fact.
"""
from __future__ import annotations

from django.utils import timezone

from apps.events import webhooks

from . import activity
from .models import Post

AP = Post.Approval

# Webhook event types (Orqelo answers 200 and ignores types it doesn't know yet).
APPROVAL_REQUESTED = "post.approval_requested"
APPROVED = "post.approved"
REJECTED = "post.rejected"


def decide(post: Post, user, *, is_new: bool) -> bool:
    """Set post.approval for a save by `user`. Returns True when the post was
    just submitted for approval. Doesn't save."""
    if not post.scheduled_at:
        post.approval = AP.NONE
        return False
    if not post.tenant.require_approval:
        # Leave posts that were already waiting alone until an approver acts.
        if post.approval not in (AP.PENDING, AP.REJECTED):
            post.approval = AP.NONE
        return False
    if not user.can_approve:
        was = post.approval
        post.approval = AP.PENDING
        return was != AP.PENDING
    if is_new:
        _stamp(post, user, AP.APPROVED)
    return False


def released(post: Post) -> bool:
    """May the post's targets be scheduled?"""
    return post.approval in (AP.NONE, AP.APPROVED)


def _stamp(post: Post, user, status: str, note: str = "") -> None:
    post.approval = status
    post.approval_by = user.user_id
    post.approval_by_name = getattr(user, "user_name", "") or ""
    post.approval_at = timezone.now()
    post.approval_note = note


def approve(post: Post, user, note: str = "") -> bool:
    """Mark approved. Returns True when the time had passed (it goes out now)."""
    late = bool(post.scheduled_at and post.scheduled_at < timezone.now())
    if late:
        post.scheduled_at = timezone.now()
    _stamp(post, user, AP.APPROVED, note)
    return late


def reject(post: Post, user, note: str) -> None:
    _stamp(post, user, AP.REJECTED, note)


def _data(post: Post, **extra) -> dict:
    return {
        "post_id": post.id,
        "author_id": post.created_by,
        "author_name": post.created_by_name,
        "caption_preview": (post.caption or "")[:140],
        "scheduled_at": post.scheduled_at.isoformat() if post.scheduled_at else None,
        "platforms": sorted({t.account.platform for t in post.targets.select_related("account")}),
        **extra,
    }


def submitted(post: Post, user) -> None:
    activity.record(post, activity.A.SUBMITTED, user,
                    scheduled_at=post.scheduled_at.isoformat() if post.scheduled_at else None)
    webhooks.emit(post.tenant, APPROVAL_REQUESTED, _data(post))


def notify_approved(post: Post, user, late: bool) -> None:
    activity.record(post, activity.A.APPROVED, user, **({"note": post.approval_note} if post.approval_note else {}),
                    **({"late": True} if late else {}))
    webhooks.emit(post.tenant, APPROVED, _data(post, approver_name=post.approval_by_name,
                                                 note=post.approval_note))


def notify_rejected(post: Post, user) -> None:
    activity.record(post, activity.A.REJECTED, user, note=post.approval_note)
    webhooks.emit(post.tenant, REJECTED, _data(post, approver_name=post.approval_by_name,
                                                 note=post.approval_note))
