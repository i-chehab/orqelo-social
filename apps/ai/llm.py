"""LLM access behind one function, so it can later point at Orqelo's own
multi-LLM layer instead of calling a provider directly.

Today: Anthropic Messages API (POST https://api.anthropic.com/v1/messages,
headers x-api-key + anthropic-version, response content[].text + usage).
The model is never hard-coded: set AI_CAPTIONS_MODEL.
"""

from dataclasses import dataclass

import requests
from django.conf import settings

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


def is_configured() -> bool:
    return bool(settings.ANTHROPIC_API_KEY and settings.AI_CAPTIONS_MODEL)


def complete(system: str, user: str, max_tokens: int = 1500) -> Completion:
    if not is_configured():
        raise LLMUnavailable("AI captions aren't set up on the server yet.")
    try:
        resp = requests.post(
            ANTHROPIC_URL,
            headers={
                "x-api-key": settings.ANTHROPIC_API_KEY,
                "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json",
            },
            json={
                "model": settings.AI_CAPTIONS_MODEL,
                "max_tokens": max_tokens,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
            timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        raise LLMUnavailable("The AI service didn't respond. Try again.") from exc

    if resp.status_code in (429, 529) or resp.status_code >= 500:
        raise LLMUnavailable("The AI service is busy. Try again in a minute.")
    if resp.status_code >= 400:
        # 401/403/404 usually mean a bad key or model name: a server config problem.
        raise LLMUnavailable(f"AI request rejected ({resp.status_code}); check the server's AI settings.")

    body = resp.json()
    text = "".join(b.get("text", "") for b in body.get("content", []) if b.get("type") == "text")
    usage = body.get("usage") or {}
    return Completion(
        text=text,
        model=body.get("model", settings.AI_CAPTIONS_MODEL),
        input_tokens=int(usage.get("input_tokens", 0)),
        output_tokens=int(usage.get("output_tokens", 0)),
    )
