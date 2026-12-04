"""Shared HTTP client for Meta's Graph API (Facebook Pages + Instagram)."""

import requests
from django.conf import settings

from .base import AuthError, PermanentError, RetryableError

TIMEOUT = 30
RATE_LIMIT_CODES = {4, 9, 17, 32, 613}
TOKEN_ERROR_CODE = 190


def graph_url(host: str = "graph.facebook.com") -> str:
    return f"https://{host}/{settings.META_GRAPH_VERSION}"


def raise_for_graph_error(resp: requests.Response, label: str = "Meta") -> dict:
    """Map a Graph API response to our error classes, or return its JSON body."""
    try:
        body = resp.json()
    except ValueError:
        body = {}

    if resp.status_code >= 500:
        raise RetryableError(f"{label} {resp.status_code}: {resp.text[:300]}")
    if isinstance(body, dict) and "error" in body:
        err = body["error"]
        code = err.get("code")
        msg = f"[{code}/{err.get('error_subcode')}] {err.get('message')}"
        if code == TOKEN_ERROR_CODE:
            raise AuthError(msg)
        if code in RATE_LIMIT_CODES or err.get("is_transient"):
            raise RetryableError(msg)
        raise PermanentError(msg)
    if resp.status_code >= 400:
        raise PermanentError(f"{label} {resp.status_code}: {resp.text[:300]}")
    return body


class MetaGraph:
    def __init__(self, access_token: str | None, host: str = "graph.facebook.com", label="Meta"):
        self.token = access_token
        self.base = graph_url(host)
        self.label = label

    def call(self, method: str, path: str, **params) -> dict:
        absolute = path.startswith("https://")  # e.g. a paging.next URL, already signed
        if self.token and not absolute:
            params.setdefault("access_token", self.token)
        url = path if absolute else f"{self.base}/{path}"
        try:
            if method == "GET":
                resp = requests.get(url, params=params, timeout=TIMEOUT)
            else:
                resp = requests.post(url, data=params, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise RetryableError(f"Network error: {exc}") from exc
        return raise_for_graph_error(resp, self.label)

    def upload_hosted_file(self, upload_url: str, file_url: str) -> None:
        """rupload.facebook.com: Meta downloads the video from file_url."""
        try:
            resp = requests.post(
                upload_url,
                headers={"Authorization": f"OAuth {self.token}", "file_url": file_url},
                timeout=TIMEOUT,
            )
        except requests.RequestException as exc:
            raise RetryableError(f"Network error during upload: {exc}") from exc
        body = raise_for_graph_error(resp, f"{self.label} upload")
        if not body.get("success"):
            raise PermanentError(f"{self.label} upload failed: {resp.text[:300]}")
