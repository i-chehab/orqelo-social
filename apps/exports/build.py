"""Build a workspace export: a zip streamed straight into object storage.

zipfile writes to a non-seekable stream (data descriptors), and the stream
uploads itself to the bucket in multipart chunks, so nothing touches the
server's disk and memory stays at about one part.
"""

import csv
import io
import json
import logging
import uuid
import zipfile
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.posts import storage

log = logging.getLogger(__name__)
PART = 16 * 1024 * 1024  # S3 parts must be >= 5 MB (except the last)
COPY = 1024 * 1024
KEEP_DAYS = 7

README = """Social Studio export
===================

workspace.json   workspace settings
accounts.csv     connected accounts (no passwords or tokens)
posts.json       every post with its accounts, captions, options, status, links and latest numbers
posts.csv        the same, one row per post and account
activity.csv     who did what and when
media.csv        the media library; files are in media/ when included
reports/         monthly PDF reports
bio.json         the link-in-bio page

Times are UTC (ISO 8601). Made {when}.
"""


class MultipartWriter(io.RawIOBase):
    """A write-only stream that uploads to the bucket in parts."""

    def __init__(self, key: str, content_type: str):
        self.key, self.s3, self.bucket = key, storage._client(), settings.S3["BUCKET"]
        self.upload_id = self.s3.create_multipart_upload(Bucket=self.bucket, Key=key,
                                                         ContentType=content_type)["UploadId"]
        self.buf, self.parts, self.size = bytearray(), [], 0

    def writable(self):
        return True

    def write(self, b) -> int:
        self.buf += b
        self.size += len(b)
        while len(self.buf) >= PART:
            self._send(bytes(self.buf[:PART]))
            del self.buf[:PART]
        return len(b)

    def _send(self, data: bytes):
        n = len(self.parts) + 1
        etag = self.s3.upload_part(Bucket=self.bucket, Key=self.key, UploadId=self.upload_id,
                                   PartNumber=n, Body=data)["ETag"]
        self.parts.append({"ETag": etag, "PartNumber": n})

    def finish(self):
        if self.buf or not self.parts:
            self._send(bytes(self.buf))
            self.buf.clear()
        self.s3.complete_multipart_upload(Bucket=self.bucket, Key=self.key, UploadId=self.upload_id,
                                          MultipartUpload={"Parts": self.parts})

    def abort(self):
        try:
            self.s3.abort_multipart_upload(Bucket=self.bucket, Key=self.key, UploadId=self.upload_id)
        except Exception:
            log.warning("Could not abort multipart upload %s", self.key)


def _csv(rows: list[list]) -> bytes:
    from apps.analytics.api import _cell

    out = io.StringIO()
    w = csv.writer(out)
    for r in rows:
        w.writerow([_cell(c) if isinstance(c, str) else ("" if c is None else c) for c in r])
    return ("﻿" + out.getvalue()).encode("utf-8")


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def _safe(name: str) -> str:
    keep = "".join(c if c.isalnum() or c in "-_." else "_" for c in (name or ""))
    return keep.strip("._")[:80] or "file"


def workspace_data(tenant) -> dict:
    return {
        "id": tenant.external_id, "name": tenant.name, "timezone": tenant.timezone,
        "require_approval": tenant.require_approval, "utm_domains": tenant.utm_domains,
        "utm_campaign": tenant.utm_campaign, "monthly_report_language": tenant.monthly_report_language,
        "calendar_seasons": tenant.calendar_seasons, "limits": tenant.limits,
        "exported_at": timezone.now().isoformat(),
    }


def posts_data(tenant) -> list[dict]:
    from apps.analytics.api import latest
    from apps.posts.models import Post

    posts = (Post.objects.for_tenant(tenant).order_by("id")
             .prefetch_related("postmedia_set__asset", "targets__account", "targets__metrics"))
    out = []
    for p in posts.iterator(chunk_size=200):
        out.append({
            "id": p.id, "format": p.format, "caption": p.caption, "scheduled_at": _iso(p.scheduled_at),
            "created_by": p.created_by, "created_by_name": p.created_by_name, "created_at": _iso(p.created_at),
            "approval": p.approval, "approval_by_name": p.approval_by_name, "approval_note": p.approval_note,
            "repeat_weeks": p.repeat_weeks, "repeat_until": p.repeat_until.isoformat() if p.repeat_until else None,
            "repeated_from": p.repeated_from_id, "utm_campaign": p.utm_campaign,
            "media": [{"id": pm.asset_id, "alt_text": pm.alt_text, "url": pm.asset.public_url}
                      for pm in sorted(p.postmedia_set.all(), key=lambda x: x.position)],
            "accounts": [{
                "platform": t.account.platform, "account": t.account.display_name,
                "caption": t.caption_override or None, "options": t.options, "status": t.status,
                "publish_at": _iso(t.publish_at), "published_at": _iso(t.published_at),
                "url": t.external_url, "error": t.last_error,
                "metrics": (latest(t)[1] or None),
            } for t in p.targets.all()],
        })
    return out


def build(export) -> None:
    """Fill export.storage_key and size_bytes, or raise."""
    from apps.accounts.models import SocialAccount
    from apps.analytics.models import Report
    from apps.audit.api import EXPORT_MAX, entries
    from apps.posts.models import MediaAsset

    tenant = export.tenant
    key = f"{tenant.external_id}/exports/{timezone.now():%Y%m%d}-{export.id}-{uuid.uuid4().hex}.zip"
    out = MultipartWriter(key, "application/zip")
    try:
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            z.writestr("README.txt", README.format(when=timezone.now().isoformat()))
            z.writestr("workspace.json", json.dumps(workspace_data(tenant), ensure_ascii=False, indent=2))
            accounts = SocialAccount.objects.for_tenant(tenant).order_by("platform", "display_name")
            z.writestr("accounts.csv", _csv([["platform", "name", "platform id", "status", "connected"]] + [
                [a.platform, a.display_name, a.external_id, a.status, _iso(a.created_at)] for a in accounts]))
            posts = posts_data(tenant)
            z.writestr("posts.json", json.dumps(posts, ensure_ascii=False, indent=2))
            rows = [["post id", "format", "caption", "scheduled at", "platform", "account", "status",
                     "published at", "url", "error"]]
            for p in posts:
                for t in p["accounts"] or [{}]:
                    rows.append([p["id"], p["format"], t.get("caption") or p["caption"], p["scheduled_at"],
                                 t.get("platform"), t.get("account"), t.get("status"), t.get("published_at"),
                                 t.get("url"), t.get("error")])
            z.writestr("posts.csv", _csv(rows))
            acts = entries(tenant, {}, "", "", EXPORT_MAX)
            z.writestr("activity.csv", _csv([["time", "who", "user id", "action", "post", "account", "platform", "detail"]] + [
                [_iso(r["at"]), r["actor_name"], r["actor"], r["action"], r["post_id"], r["account_name"],
                 r["platform"], json.dumps(r["detail"], ensure_ascii=False)] for r in acts]))
            media = list(MediaAsset.objects.for_tenant(tenant).order_by("id"))
            names = {m.id: f"media/{m.id}-{_safe(m.original_name or m.storage_key.rsplit('/', 1)[-1])}" for m in media}
            z.writestr("media.csv", _csv([["id", "file", "name", "type", "bytes", "tags", "url"]] + [
                [m.id, names[m.id] if export.include_media else "", m.original_name, m.mime_type, m.size_bytes,
                 " ".join(m.tags or []), m.public_url] for m in media]))
            if export.include_media:
                for m in media:
                    _copy(z, names[m.id], m.storage_key, zipfile.ZIP_STORED)
            for r in Report.objects.for_tenant(tenant).order_by("month"):
                _copy(z, f"reports/{r.month:%Y-%m}-{r.language}.pdf", r.storage_key, zipfile.ZIP_STORED)
            bio = getattr(tenant, "bio_page", None)
            if bio:
                z.writestr("bio.json", json.dumps({
                    "enabled": bio.enabled, "slug": bio.slug, "title": bio.title, "bio": bio.bio,
                    "language": bio.language, "avatar_url": bio.avatar_url, "links": bio.links,
                    "show_recent_posts": bio.show_recent_posts}, ensure_ascii=False, indent=2))
        out.finish()
    except BaseException:
        out.abort()
        raise
    export.storage_key, export.size_bytes = key, out.size
    export.expires_at = timezone.now() + timedelta(days=KEEP_DAYS)


def _copy(z: zipfile.ZipFile, name: str, key: str, compress: int) -> None:
    """Stream one object from the bucket into the zip. A missing file is noted, not fatal."""
    try:
        body = storage.open_stream(key)
    except Exception as exc:
        z.writestr(name + ".missing.txt", f"Couldn't read {key}: {exc}")
        return
    info = zipfile.ZipInfo(name, date_time=timezone.now().timetuple()[:6])
    info.compress_type = compress
    with z.open(info, "w", force_zip64=True) as dst:
        while chunk := body.read(COPY):
            dst.write(chunk)
