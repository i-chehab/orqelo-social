"""LinkedIn connect flow (OpenID Connect + Share on LinkedIn).

authorize: https://www.linkedin.com/oauth/v2/authorization
token:     https://www.linkedin.com/oauth/v2/accessToken
userinfo:  https://api.linkedin.com/v2/userinfo  (sub = member ID)

Tokens last 60 days. LinkedIn issues refresh tokens only to approved
partners, so we store expires_at and the user reconnects when it lapses.
If a refresh_token does come back, we keep it for a later refresh job.
"""

from datetime import timedelta
from urllib.parse import urlencode

import logging

import requests
from django.conf import settings
from django.utils import timezone

from apps.tenants.models import Tenant

from ..models import Platform, SocialAccount
from .common import ConnectError, make_state, save_account, tenant_from_state

log = logging.getLogger(__name__)

NAME = "linkedin"
AUTHORIZE_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
USERINFO_URL = "https://api.linkedin.com/v2/userinfo"
TIMEOUT = 30


def is_configured() -> bool:
    return bool(settings.LINKEDIN_CLIENT_ID and settings.LINKEDIN_CLIENT_SECRET)


def scopes() -> list[str]:
    s = list(settings.LINKEDIN_OAUTH_SCOPES)
    if settings.LINKEDIN_ORGANIZATIONS:
        # Post as Pages the member administers, and list those Pages.
        s += [x for x in ("w_organization_social", "rw_organization_admin") if x not in s]
    return s


def build_authorize_url(tenant: Tenant, user_id: str, return_url: str) -> str:
    params = {
        "response_type": "code",
        "client_id": settings.LINKEDIN_CLIENT_ID,
        "redirect_uri": settings.LINKEDIN_OAUTH_REDIRECT_URI,
        "state": make_state(NAME, tenant, user_id, return_url),
        "scope": " ".join(scopes()),
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def complete_connect(state: dict, code: str) -> int:
    tenant = tenant_from_state(state)
    try:
        resp = requests.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": settings.LINKEDIN_CLIENT_ID,
                "client_secret": settings.LINKEDIN_CLIENT_SECRET,
                "redirect_uri": settings.LINKEDIN_OAUTH_REDIRECT_URI,
            },
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        token = resp.json()
        access = token["access_token"]

        me = requests.get(
            USERINFO_URL, headers={"Authorization": f"Bearer {access}"}, timeout=TIMEOUT
        )
        me.raise_for_status()
        profile = me.json()
        sub = profile["sub"]
    except (requests.RequestException, KeyError, ValueError) as exc:
        raise ConnectError("token_exchange_failed") from exc

    expires_in = token.get("expires_in")
    common = {
        "access_token": access,
        "refresh_token": token.get("refresh_token", ""),
        "token_expires_at": (
            timezone.now() + timedelta(seconds=int(expires_in)) if expires_in else None
        ),
        "scopes": (token.get("scope") or "").replace(",", " ").split(),
        "status": SocialAccount.Status.ACTIVE,
    }
    saved = int(save_account(
        state, tenant, Platform.LINKEDIN, f"urn:li:person:{sub}", {
            **common,
            "display_name": profile.get("name", ""),
            "extra": {"connected_by": state["uid"], "kind": "person"},
        },
    ))
    if settings.LINKEDIN_ORGANIZATIONS and "w_organization_social" in common["scopes"]:
        for org_id, name in _postable_organizations(access).items():
            saved += save_account(
                state, tenant, Platform.LINKEDIN, f"urn:li:organization:{org_id}", {
                    **common,
                    "display_name": name,
                    "extra": {"connected_by": state["uid"], "kind": "organization"},
                },
            )
    return saved


POSTING_ROLES = {"ADMINISTRATOR", "CONTENT_ADMINISTRATOR"}
API = "https://api.linkedin.com/rest"


def _headers(access: str) -> dict:
    return {
        "Authorization": f"Bearer {access}",
        "Linkedin-Version": settings.LINKEDIN_API_VERSION,
        "X-Restli-Protocol-Version": "2.0.0",
    }


def _postable_organizations(access: str) -> dict[str, str]:
    """{org id: name} for Pages where the member is an approved admin or content admin.

    Best effort: if LinkedIn refuses (scope not granted yet), the personal
    profile is still connected.
    """
    org_ids: list[str] = []
    try:
        start = 0
        for _ in range(10):  # pagination guard
            r = requests.get(
                f"{API}/organizationAcls",
                params={"q": "roleAssignee", "state": "APPROVED", "start": start, "count": 100},
                headers=_headers(access), timeout=TIMEOUT,
            )
            r.raise_for_status()
            body = r.json()
            for el in body.get("elements", []):
                urn = el.get("organization") or el.get("organizationTarget") or ""
                if el.get("role") in POSTING_ROLES and urn.startswith("urn:li:organization:"):
                    oid = urn.rsplit(":", 1)[1]
                    if oid not in org_ids:
                        org_ids.append(oid)
            links = (body.get("paging") or {}).get("links") or []
            if not any(link.get("rel") == "next" for link in links):
                break
            start += 100
        if not org_ids:
            return {}
        r = requests.get(
            f"{API}/organizationsLookup?ids=List({','.join(org_ids)})",
            headers=_headers(access), timeout=TIMEOUT,
        )
        r.raise_for_status()
        results = r.json().get("results") or {}
    except (requests.RequestException, ValueError):
        log.warning("Could not list LinkedIn organizations; connected the profile only",
                    exc_info=True)
        return {}
    return {oid: (results.get(oid) or {}).get("localizedName") or f"Organization {oid}"
            for oid in org_ids}
