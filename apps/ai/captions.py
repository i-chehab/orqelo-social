"""Rewrite one caption for each selected platform."""

import json
import re

from .llm import Completion, complete

PLATFORM_GUIDE = {
    "instagram": "Instagram: hook in the first line, short paragraphs, emojis allowed, "
                 "3-8 relevant hashtags at the end. Max 2200 characters.",
    "facebook": "Facebook Page: conversational, 1-3 short paragraphs, at most 2 hashtags, "
                "a clear call to action if it fits.",
    "linkedin": "LinkedIn: professional and specific, a strong first line, short lines, "
                "no more than 3 hashtags, no emoji spam. Max 3000 characters.",
    "youtube": "YouTube: give a 'title' (max 100 characters, searchable, no clickbait) and a "
               "'caption' used as the description (2-4 sentences, then 3-5 hashtags).",
    "tiktok": "TikTok: very short, casual, a hook, 3-5 hashtags. Max 2200 characters.",
    "x": "X: one punchy line or two, 0-2 hashtags, no link unless given. Max 280 characters "
         "(a link counts as 23).",
}

SYSTEM = """You write social media captions for small businesses.
Rewrite the user's draft for each requested platform, following that platform's guide.

Rules:
- Keep the facts in the draft. Never invent prices, dates, offers, places, names or claims.
- Language: {language_rule}
- Keep any brand names, product names and links exactly as written.
- Output ONLY a JSON object, no prose and no code fences, shaped like:
  {{"instagram": {{"caption": "..."}}, "youtube": {{"title": "...", "caption": "..."}}}}
  with exactly one key per requested platform."""

LANGUAGE_RULES = {
    "auto": "write in the same language and dialect as the draft (Arabic stays Arabic, "
            "Lebanese/Gulf dialect stays dialect, English stays English).",
    "en": "write in English.",
    "ar": "write in Modern Standard Arabic unless the draft uses a dialect; then keep that dialect.",
    "ar+en": "write in Arabic first, then the same caption in English below it.",
}


class CaptionError(Exception):
    pass


def build_prompt(draft: str, platforms: list[str], fmt: str, language: str, tone: str) -> tuple[str, str]:
    system = SYSTEM.format(language_rule=LANGUAGE_RULES.get(language, LANGUAGE_RULES["auto"]))
    guides = "\n".join(f"- {PLATFORM_GUIDE[p]}" for p in platforms)
    user = (
        f"Post format: {fmt}\n"
        f"Tone: {tone or 'match the draft'}\n"
        f"Platforms and guides:\n{guides}\n\n"
        f"Draft:\n<<<\n{draft.strip()}\n>>>"
    )
    return system, user


def parse_variants(text: str, platforms: list[str]) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < 0:
        raise CaptionError("The AI reply wasn't JSON.")
    try:
        data = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as exc:
        raise CaptionError("The AI reply wasn't valid JSON.") from exc

    out = {}
    for p in platforms:
        item = data.get(p)
        if isinstance(item, str):
            item = {"caption": item}
        if not isinstance(item, dict) or not isinstance(item.get("caption"), str):
            raise CaptionError(f"The AI reply had no caption for {p}.")
        variant = {"caption": item["caption"].strip()}
        if p == "youtube" and isinstance(item.get("title"), str):
            variant["title"] = item["title"].strip()[:100]
        out[p] = variant
    return out


def generate(draft: str, platforms: list[str], fmt: str, language: str = "auto",
             tone: str = "", tenant_id: str = "") -> tuple[dict, Completion]:
    system, user = build_prompt(draft, platforms, fmt, language, tone)
    completion = complete(system, user, tenant_id=tenant_id)
    return parse_variants(completion.text, platforms), completion
