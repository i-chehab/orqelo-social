"""Tracking tags (UTM) on links to the workspace's own sites.

When a workspace lists its domains (Settings → Link tracking), links to those
domains (and their subdomains) in captions and link fields get
utm_source=<platform>, utm_medium=social and utm_campaign=<post's campaign or
the workspace default> when they are published. Links that already carry any
utm_* parameter are left alone, and links to other sites are never touched.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MAX_DOMAINS = 20
DEFAULT_CAMPAIGN = "social"
URL_RE = re.compile(r"https?://[^\s<>\"'«»]+", re.IGNORECASE)
TRAILING = ".,;:!?)]}،؛؟"  # incl. Arabic comma, semicolon, question mark
_DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9-]{1,63}\.)+[a-z]{2,63}$")


def clean_domain(d: str) -> str:
    d = str(d).strip().lower()
    d = re.sub(r"^https?://", "", d).split("/")[0].split(":")[0]
    d = d.removeprefix("www.")
    if not _DOMAIN_RE.match(d):
        raise ValueError(f"{d or '(empty)'} isn't a domain like example.com.")
    return d


def clean_domains(domains) -> list[str]:
    if isinstance(domains, str):
        domains = re.split(r"[\s,]+", domains)
    out: list[str] = []
    for d in domains or []:
        if str(d).strip():
            c = clean_domain(d)
            if c not in out:
                out.append(c)
    if len(out) > MAX_DOMAINS:
        raise ValueError(f"Up to {MAX_DOMAINS} domains.")
    return out


def _ours(host: str, domains: list[str]) -> bool:
    host = (host or "").lower().split(":")[0]
    return any(host == d or host.endswith("." + d) for d in domains)


def tag_url(url: str, source: str, campaign: str, domains: list[str]) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if not _ours(parts.hostname or "", domains):
        return url
    query = parse_qsl(parts.query, keep_blank_values=True)
    if any(k.lower().startswith("utm_") for k, _ in query):
        return url
    query += [("utm_source", source), ("utm_medium", "social"), ("utm_campaign", campaign or DEFAULT_CAMPAIGN)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urlencode(query), parts.fragment))


def tag_text(text: str, source: str, campaign: str, domains: list[str]) -> str:
    if not text or not domains:
        return text

    def repl(m: re.Match) -> str:
        url = m.group(0)
        tail = ""
        while url and url[-1] in TRAILING:
            # keep a ")" that closes a "(" inside the URL (Wikipedia-style links)
            if url[-1] == ")" and url.count("(") >= url.count(")"):
                break
            tail = url[-1] + tail
            url = url[:-1]
        return tag_url(url, source, campaign, domains) + tail

    return URL_RE.sub(repl, text)


def settings_for(target) -> tuple[list[str], str]:
    tenant = target.post.tenant
    return list(tenant.utm_domains or []), (target.post.utm_campaign or tenant.utm_campaign or DEFAULT_CAMPAIGN)


def for_target(target, text: str) -> str:
    domains, campaign = settings_for(target)
    return tag_text(text, target.account.platform, campaign, domains)


def link_for_target(target, url: str) -> str:
    domains, campaign = settings_for(target)
    return tag_url(url, target.account.platform, campaign, domains) if url and domains else url
