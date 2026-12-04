from apps.accounts.models import Platform, SocialAccount

from .base import (
    AuthError,
    BaseAdapter,
    PermanentError,
    PublishError,
    PublishResult,
    RetryableError,
)
from .instagram import InstagramAdapter
from .stubs import FacebookAdapter, LinkedInAdapter, TikTokAdapter, YouTubeAdapter

REGISTRY: dict[str, type[BaseAdapter]] = {
    Platform.INSTAGRAM: InstagramAdapter,
    Platform.FACEBOOK: FacebookAdapter,
    Platform.LINKEDIN: LinkedInAdapter,
    Platform.YOUTUBE: YouTubeAdapter,
    Platform.TIKTOK: TikTokAdapter,
}


def get_adapter(account: SocialAccount) -> BaseAdapter:
    return REGISTRY[account.platform](account)


__all__ = [
    "AuthError",
    "BaseAdapter",
    "PermanentError",
    "PublishError",
    "PublishResult",
    "REGISTRY",
    "RetryableError",
    "get_adapter",
]
