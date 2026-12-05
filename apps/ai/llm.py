"""LLM access behind one function.

AI_PROVIDER picks the backend:

anthropic (default)
    Anthropic Messages API (POST https://api.anthropic.com/v1/messages, headers
    x-api-key + anthropic-version, response content[].text + usage). The model is
    never hard-coded: set AI_CAPTIONS_MODEL.

orqelo
    Orqelo's own LLM layer, so usage lands in Orqelo's per-tenant metering and
    budgets. The endpoint does not exist in Orqelo yet; the contract this client
    expects is in docs/ORQELO_INTEGRATION.md ("AI captions endpoint"):
        POST ORQELO_AI_URL
        Authorization: Bearer ORQELO_AI_KEY
        X-Tenant-ID: <Orqelo tenant id>       (must be a real, non-zero tenant)
        X-Request-ID: <current request id>
        {"system": str, "messages": [{"role": "user", "content": str}], "max_tokens": int}
      -> 200 {"data": {"content": str, "model": str,
                       "usage": {"prompt_tokens": int, "completion_tokens": int}}}
      Orqelo picks the model; AI_CAPTIONS_MODEL is ignored.
"""

from dataclasses import dataclass

import requests
from django.conf import settings

from config.request_id import current as current_request_id

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
TIMEOUT = 60


class LLMUnavailable(Exception):
    """Not configured, overloaded, or failing. Message is safe to show users."""


@dataclass
class Completion:
    text: str
    model: str
    input_tokens: int
    output_tokens: int


def provider() -> str:
    return settings.AI_PROVIDER


def is_configured() -> bool:
    if provider() == "orqelo":
        return bool(settings.ORQELO_AI_URL and settings.ORQELO_AI_KEY)
    return bool(settings.ANTHROPIC_API_KEY and settings.AI_CAPTIONS_MODEL)


def complete(system: str, user: str, max_tokens: int = 1500, tenant_id: str = "") -> Completion:
    if not is_configured():
        raise LLMUnavailable("AI captions aren't set up on the server yet.")
    if provider() == "orqelo":
        return _orqelo(system, user, max_tokens, tenant_id)
    return _anthropic(system, user, max_tokens)


def _post(url: str, headers: dict, payload: dict) -> requests.Response:
    try:
        return requests.post(url, headers=headers, json=payload, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise LLMUnavailable("The AI service didn't respond. Try again.") from exc


def _check(resp: requests.Response) -> None:
    if resp.status_code in (429, 529) or resp.status_code >= 500:
        raise LLMUnavailable("The AI service is busy. Try again in a minute.")
    if resp.status_code >= 400:
        # 401/403/404 usually mean a bad key, URL or model name: a server config problem.
        raise LLMUnavailable(f"AI request rejected ({resp.status_code}); check the server's AI settings.")


def _anthropic(system: str, user: str, max_tokens: int) -> Completion:
    resp = _post(
        ANTHROPIC_URL,
        {
            "x-api-key": settings.ANTHROPIC_API_KEY,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        },
        {
            "model": settings.AI_CAPTIONS_MODEL,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        },
    )
    _check(resp)
    body = resp.json()
    text = "".join(b.get("text", "") for b in body.get("content", []) if b.get("type") == "text")
    usage = body.get("usage") or {}
    return Completion(
        text=text,
        model=body.get("model", settings.AI_CAPTIONS_MODEL),
        input_tokens=int(usage.get("input_tokens", 0)),
        output_tokens=int(usage.get("output_tokens", 0)),
    )


def _orqelo(system: str, user: str, max_tokens: int, tenant_id: str) -> Completion:
    # Orqelo skips its per-tenant controls for tenant 0, so never call without one.
    if not tenant_id or tenant_id == "0":
        raise LLMUnavailable("AI captions need a tenant.")
    resp = _post(
        settings.ORQELO_AI_URL,
        {
            "Authorization": f"Bearer {settings.ORQELO_AI_KEY}",
            "X-Tenant-ID": tenant_id,
            "X-Request-ID": current_request_id.get(),
            "Content-Type": "application/json",
        },
        {"system": system, "messages": [{"role": "user", "content": user}], "max_tokens": max_tokens},
    )
    # Statuses as Orqelo's caption route answers them (prompt 3 report, 2026-12-05).
    if resp.status_code == 402:
        raise LLMUnavailable("Your AI budget for this month is used up.")
    if resp.status_code == 403:  # feature not granted, or tenant inactive
        raise LLMUnavailable("AI captions aren't turned on for your workspace.")
    _check(resp)
    try:
        data = resp.json()["data"]
        usage = data.get("usage") or {}
        return Completion(
            text=str(data["content"]),
            model=str(data.get("model", "")),
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise LLMUnavailable("The AI service sent an unexpected reply.") from exc
