from dataclasses import dataclass, field
from typing import Literal

from apps.accounts.models import SocialAccount
from apps.posts.models import Post, PostTarget


class PublishError(Exception):
    """Base class. Message is stored on the target and shown to the user."""


class RetryableError(PublishError):
    """Transient: network, 5xx, rate limit. The task retries with backoff."""


class PermanentError(PublishError):
    """Bad input or unsupported format. Retrying won't help."""


class AuthError(PermanentError):
    """Token revoked or expired. The account is flagged for reconnect."""


class DeferError(PublishError):
    """Not an error in the post: a platform quota is full. Re-schedule later
    without counting it as a failed attempt."""

    def __init__(self, message: str, retry_in: int):
        super().__init__(message)
        self.retry_in = retry_in


@dataclass
class PublishResult:
    # "inbox": delivered as a draft the user must finish in the platform's app
    status: Literal["published", "processing", "inbox"]
    external_post_id: str = ""
    external_url: str = ""
    state: dict = field(default_factory=dict)  # saved to PostTarget.state
    retry_in: int = 30  # seconds until next poll when status == "processing"
    # Something that went wrong after the post itself went live (shown on the
    # "published" timeline entry; the target still counts as published).
    note: str = ""


class BaseAdapter:
    """One adapter per platform.

    publish() may be called several times for the same target: the first call
    starts the upload, and later calls resume from target.state (for example
    to poll a video container until the platform finishes processing it).
    Adapters must be safe to call again after a "processing" result.
    """

    platform: str
    supported_formats: set[str] = set()

    def __init__(self, account: SocialAccount):
        self.account = account

    def validate(self, target: PostTarget) -> None:
        post = target.post
        if post.format not in self.supported_formats:
            raise PermanentError(
                f"{self.platform} does not support format '{post.format}' in this adapter."
            )

    def publish(self, target: PostTarget) -> PublishResult:
        raise NotImplementedError

    # helpers -------------------------------------------------------------
    @staticmethod
    def media_of(post: Post):
        """The post's media in order; each asset carries .alt_text for this post."""
        rows = post.postmedia_set.select_related("asset").order_by("position")
        out = []
        for row in rows:
            row.asset.alt_text = row.alt_text
            out.append(row.asset)
        return out


def check_link(url: str) -> None:
    """A link option must be an absolute http(s) URL."""
    from urllib.parse import urlparse

    u = urlparse(url or "")
    if u.scheme not in ("http", "https") or not u.netloc or len(url) > 2000:
        raise PermanentError("The link must be a full web address starting with https://")
