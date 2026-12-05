from apps.accounts.models import Platform, SocialAccount

from .base import (
    AuthError,
    BaseAdapter,
    DeferError,
    PermanentError,
    PublishError,
    PublishResult,
    RetryableError,
)
from .facebook import FacebookPageAdapter
from .instagram import InstagramAdapter
from .linkedin import LinkedInAdapter
from .tiktok import TikTokAdapter
from .x import XAdapter
from .youtube import YouTubeAdapter

REGISTRY: dict[str, type[BaseAdapter]] = {
    Platform.INSTAGRAM: InstagramAdapter,
    Platform.FACEBOOK: FacebookPageAdapter,
    Platform.LINKEDIN: LinkedInAdapter,
    Platform.YOUTUBE: YouTubeAdapter,
    Platform.TIKTOK: TikTokAdapter,
    Platform.X: XAdapter,
}


def get_adapter(account: SocialAccount) -> BaseAdapter:
    return REGISTRY[account.platform](account)


__all__ = [
    "AuthError",
    "BaseAdapter",
    "DeferError",
    "PermanentError",
    "PublishError",
    "PublishResult",
    "REGISTRY",
    "RetryableError",
    "get_adapter",
]
