"""OAuth connect providers.

Each provider module exposes:
    is_configured() -> bool
    build_authorize_url(tenant, user_id, return_url) -> str
    complete_connect(state: dict, code: str) -> int   # accounts saved
"""

from . import linkedin, meta, tiktok, x, youtube

PROVIDERS = {
    meta.NAME: meta,
    linkedin.NAME: linkedin,
    youtube.NAME: youtube,
    tiktok.NAME: tiktok,
    x.NAME: x,
}
