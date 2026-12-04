"""Bulk scheduling from a CSV.

Columns (header row required, case-insensitive):
    scheduled_at  "2026-12-20 18:30" (in the given time zone) or ISO 8601 with offset
    accounts      one or more, separated by "|": account name, external ID, numeric ID,
                  or "platform:name" to disambiguate (e.g. "instagram:acme.coffee")
    caption       text (optional if the post has media)
    format        feed | carousel | reel | story  (default feed)
    media         optional, separated by "|": media library IDs or uploaded file names

Media must already be in the media library: the import never downloads URLs
(no server-side fetching of arbitrary addresses).

Every row goes through the same serializer and checks as the composer (account
ownership, per-platform rules, plan limits). Preview runs everything inside a
transaction that is rolled back; import commits each valid row in its own
savepoint and skips the rest.
"""

import csv
import io
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers

from apps.accounts.models import SocialAccount

from .models import MediaAsset

MAX_ROWS = 500
MAX_BYTES = 1024 * 1024
FORMATS = {"feed", "carousel", "reel", "story"}
LOCAL_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%d/%m/%Y %H:%M")


class RowError(Exception):
    pass


def read_csv(raw: bytes) -> list[dict]:
    if len(raw) > MAX_BYTES:
        raise serializers.ValidationError({"file": "CSV is larger than 1 MB."})
    text = raw.decode("utf-8-sig", errors="replace")  # Excel adds a BOM
    try:
        dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise serializers.ValidationError({"file": "The CSV is empty."})
    reader.fieldnames = [(f or "").strip().lower() for f in reader.fieldnames]
    missing = {"scheduled_at", "accounts"} - set(reader.fieldnames)
    if missing:
        raise serializers.ValidationError({"file": f"Missing column(s): {', '.join(sorted(missing))}."})
    rows = []
    for row in reader:
        if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
            continue  # blank line
        rows.append({k: (v or "").strip() if isinstance(v, str) else "" for k, v in row.items() if k})
        if len(rows) > MAX_ROWS:
            raise serializers.ValidationError({"file": f"At most {MAX_ROWS} rows per import."})
    return rows


def parse_when(value: str, tz: ZoneInfo) -> datetime:
    if not value:
        raise RowError("scheduled_at is empty.")
    dt = parse_datetime(value)
    if dt is None:
        for fmt in LOCAL_FORMATS:
            try:
                dt = datetime.strptime(value, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        raise RowError(f"Can't read the date '{value}'. Use 2026-12-20 18:30.")
    if timezone.is_naive(dt):
        dt = dt.replace(tzinfo=tz)
    if dt <= timezone.now():
        raise RowError("scheduled_at is in the past.")
    return dt


class Resolver:
    """Look up accounts and media by the friendly references a person types."""

    def __init__(self, tenant):
        self.accounts = list(SocialAccount.objects.filter(tenant=tenant))
        self.media = list(MediaAsset.objects.filter(tenant=tenant).order_by("-created_at"))

    def account(self, ref: str) -> SocialAccount:
        ref = ref.strip()
        platform = None
        if ":" in ref and ref.split(":", 1)[0].lower() in {a.platform for a in self.accounts}:
            platform, ref = ref.split(":", 1)
            platform = platform.lower()
        low = ref.lower()
        hits = [
            a for a in self.accounts
            if (platform is None or a.platform == platform)
            and (str(a.id) == ref or a.external_id.lower() == low or a.display_name.lower() == low)
        ]
        if not hits:
            raise RowError(f"No connected account matches '{ref}'.")
        if len(hits) > 1:
            names = ", ".join(f"{a.platform}:{a.display_name}" for a in hits)
            raise RowError(f"'{ref}' matches several accounts ({names}); write platform:name.")
        return hits[0]

    def medium(self, ref: str) -> MediaAsset:
        ref = ref.strip()
        for m in self.media:
            if str(m.id) == ref or (m.original_name and m.original_name == ref):
                return m  # newest upload wins when names repeat
        raise RowError(f"No file named '{ref}' in the media library.")


def row_to_input(row: dict, resolver: Resolver, tz: ZoneInfo) -> dict:
    when = parse_when(row.get("scheduled_at", ""), tz)
    refs = [r for r in row.get("accounts", "").split("|") if r.strip()]
    if not refs:
        raise RowError("accounts is empty.")
    accounts = [resolver.account(r) for r in refs]
    fmt = (row.get("format") or "feed").lower()
    if fmt not in FORMATS:
        raise RowError(f"format must be one of {', '.join(sorted(FORMATS))}.")
    media = [resolver.medium(r) for r in row.get("media", "").split("|") if r.strip()]
    return {
        "format": fmt,
        "caption": row.get("caption", ""),
        "scheduled_at": when.isoformat(),
        "account_ids": list(dict.fromkeys(a.id for a in accounts)),
        "media_ids": [m.id for m in media],
    }


def flatten(detail, names: dict[str, str] | None = None) -> str:
    """Readable one-line error. Per-account errors ({"targets": {"<id>": msg}})
    get the account's name instead of its numeric ID."""
    if isinstance(detail, dict) and "targets" in detail and isinstance(detail["targets"], dict):
        per = [f"{(names or {}).get(str(k), k)}: {flatten(v)}" for k, v in detail["targets"].items()]
        rest = {k: v for k, v in detail.items() if k != "targets"}
        return " ".join([flatten(rest, names)] * bool(rest) + per)
    if isinstance(detail, dict):
        parts = []
        for k, v in detail.items():
            text = flatten(v)
            parts.append(text if k in ("detail", "non_field_errors", "targets") else f"{k}: {text}")
        return " ".join(p for p in parts if p)
    if isinstance(detail, (list, tuple)):
        return " ".join(flatten(x) for x in detail)
    return str(detail)


def run(rows: list[dict], request, tz_name: str, commit: bool) -> list[dict]:
    from .api import PostSerializer  # avoid import cycle

    try:
        tz = ZoneInfo(tz_name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        raise serializers.ValidationError({"timezone": "Unknown time zone."})
    resolver = Resolver(request.user.tenant)
    names = {str(a.id): f"{a.get_platform_display()} {a.display_name}".strip() for a in resolver.accounts}
    results = []
    with transaction.atomic():
        for i, row in enumerate(rows, start=2):  # row 1 is the header
            out = {"row": i, "caption": row.get("caption", "")[:80], "ok": False}
            try:
                data = row_to_input(row, resolver, tz)
                out["scheduled_at"] = data["scheduled_at"]
                out["accounts"] = len(data["account_ids"])
                with transaction.atomic():  # savepoint per row
                    ser = PostSerializer(data=data, context={"request": request, "source": "csv"})
                    ser.is_valid(raise_exception=True)
                    post = ser.save()
                out.update(ok=True, post_id=post.id if commit else None)
            except RowError as exc:
                out["error"] = str(exc)
            except serializers.ValidationError as exc:
                out["error"] = flatten(exc.detail, names)
            results.append(out)
        if not commit:
            transaction.set_rollback(True)
    return results
