"""Placeholders. Each gets a real adapter in its own milestone.

Known constraints to design for (check current docs when implementing):
- Facebook Pages: Graph API, same Meta app and review as Instagram.
- LinkedIn: w_member_social for personal profiles; company pages need
  w_organization_social and an admin role. No stories.
- YouTube: videos.insert (Shorts = short vertical video). Confirm whether
  uploads from unverified projects are still forced to private.
- TikTok: unaudited clients can only post privately (max 5 users / 24h).
  Until the audit passes, use the inbox/draft upload flow.
"""

from .base import BaseAdapter, PermanentError


class _NotYet(BaseAdapter):
    supported_formats = set()

    def validate(self, target):
        raise PermanentError(f"Publishing to {self.platform} is not implemented yet.")

    def publish(self, target):
        self.validate(target)


class FacebookAdapter(_NotYet):
    platform = "facebook"


class LinkedInAdapter(_NotYet):
    platform = "linkedin"


class YouTubeAdapter(_NotYet):
    platform = "youtube"


class TikTokAdapter(_NotYet):
    platform = "tiktok"
