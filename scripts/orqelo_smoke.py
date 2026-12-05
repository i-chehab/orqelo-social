#!/usr/bin/env python3
"""Smoke-test a running Social Studio the way Orqelo talks to it.

Two commands:

  api       Mint tokens exactly like Orqelo's proxy (HS256; sub as a string,
            tid as a number, aud as a one-item array, exp = iat + 60, a fresh
            token per request) and walk the main API: config, accounts, a draft
            post (created, edited, searched in Arabic, deleted), media upload,
            analytics with a +02:00 date in the query, CSV export, and the token
            checks that must fail. Nothing is published: posts stay drafts and
            everything created is deleted again.

  webhooks  Listen for Social Studio's webhooks and verify each one the way
            Orqelo's Go receiver does (INT-004 v2: X-Webhook-Signature-V2 or
            -V2-Previous = "t=<ts>,v2=HMAC-SHA256(secret, '<ts>.' + body)",
            timestamp within 5 minutes, X-Webhook-Event-Id equal to the body id).

Examples:
  python scripts/orqelo_smoke.py api --base http://social-api:8000 \\
      --secret "$SOCIAL_STUDIO_JWT_SECRET" --tenant 42 --tz Asia/Beirut
  python scripts/orqelo_smoke.py webhooks --port 9099 --secret "$SOCIAL_STUDIO_WEBHOOK_SECRET"

Exit code 0 when every check passed (skips allowed), 1 otherwise.
Needs only `requests` and `PyJWT`.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import struct
import sys
import time
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import quote

import jwt
import requests


# ------------------------------------------------------------------ tokens
@dataclass
class TokenMaker:
    secret: str
    tenant: int | str
    user: str = "1"
    user_name: str = "Smoke Test"
    tenant_name: str = "Smoke tenant"
    tz: str = ""
    issuer: str = "orqelo"
    audience: str = "orqelo-social"

    def claims(self, **override) -> dict:
        now = int(time.time())
        c = {
            "sub": str(self.user), "tid": self.tenant, "user_name": self.user_name,
            "name": self.tenant_name, "limits": {}, "iss": self.issuer,
            "aud": [self.audience],  # golang-jwt's default shape
            "iat": now, "exp": now + 60,
        }
        if self.tz:
            c["tz"] = self.tz
        c.update(override)
        return {k: v for k, v in c.items() if v is not None}

    def token(self, **override) -> str:
        return jwt.encode(self.claims(**override), self.secret, algorithm="HS256")


# ------------------------------------------------------------------ results
@dataclass
class Report:
    rows: list[tuple[str, str, str]] = field(default_factory=list)

    def ok(self, name, detail=""):
        self.rows.append(("PASS", name, detail))

    def fail(self, name, detail=""):
        self.rows.append(("FAIL", name, detail))

    def skip(self, name, detail=""):
        self.rows.append(("SKIP", name, detail))

    def check(self, cond, name, detail=""):
        (self.ok if cond else self.fail)(name, detail)
        return cond

    @property
    def failed(self) -> bool:
        return any(r[0] == "FAIL" for r in self.rows)

    def print(self, out=sys.stdout):
        for status, name, detail in self.rows:
            print(f"{status:4}  {name}" + (f"  ({detail})" if detail else ""), file=out)
        n = {s: sum(1 for r in self.rows if r[0] == s) for s in ("PASS", "FAIL", "SKIP")}
        print(f"\n{n['PASS']} passed, {n['FAIL']} failed, {n['SKIP']} skipped", file=out)


def tiny_jpeg() -> bytes:
    """A 64x64 JPEG header Social Studio's probe accepts (not a viewable picture)."""
    sof = b"\x08" + struct.pack(">HH", 64, 64) + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    return (b"\xff\xd8\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0\x01\x01\0\0\x01\0\x01\0\0"
            + b"\xff\xc0" + struct.pack(">H", len(sof) + 2) + sof + b"\xff\xd9")


# ------------------------------------------------------------------ api walk
def run_api(base: str, tokens: TokenMaker, session: requests.Session | None = None,
            upload: bool = True) -> Report:
    s = session or requests.Session()
    base = base.rstrip("/")
    rep = Report()
    rid = f"smoke-{uuid.uuid4().hex[:8]}"

    def call(method, path, *, token=None, **kw):
        headers = kw.pop("headers", {})
        headers.setdefault("Authorization", f"Bearer {token or tokens.token()}")
        headers.setdefault("X-Request-ID", rid)
        return s.request(method, base + path, headers=headers, timeout=30, **kw)

    # health (no auth)
    try:
        r = s.get(base + "/healthz", timeout=10)
        rep.check(r.status_code == 200, "GET /healthz", f"HTTP {r.status_code}")
    except requests.RequestException as e:
        rep.fail("GET /healthz", str(e))
        return rep

    # tokens that must be refused
    bad = {
        "numeric sub refused": tokens.token(sub=int(tokens.user) if str(tokens.user).isdigit() else 1),
        "wrong audience refused": tokens.token(aud=["someone-else"]),
        "wrong issuer refused": tokens.token(iss="not-orqelo"),
        "expired token refused": tokens.token(iat=int(time.time()) - 600, exp=int(time.time()) - 300),
        "wrong secret refused": jwt.encode(tokens.claims(), "x" * 40, algorithm="HS256"),
    }
    for name, tok in bad.items():
        r = call("GET", "/api/v1/config/", token=tok)
        rep.check(r.status_code in (401, 403), name, f"HTTP {r.status_code}")

    # config reflects the token
    r = call("GET", "/api/v1/config/")
    if rep.check(r.status_code == 200, "GET /api/v1/config/", f"HTTP {r.status_code}"):
        cfg = r.json()
        if tokens.tz:
            rep.check(cfg.get("timezone") == tokens.tz, "business time zone from tz claim",
                      f"got {cfg.get('timezone')!r}")
        rep.ok("feature flags", ", ".join(f"{k}={v}" for k, v in cfg.items() if isinstance(v, bool)))
    r = call("GET", "/api/v1/usage/")
    rep.check(r.status_code == 200, "GET /api/v1/usage/", f"HTTP {r.status_code}")
    r = call("GET", "/api/v1/attention/")
    rep.check(r.status_code == 200, "GET /api/v1/attention/", f"HTTP {r.status_code}")

    # request id is echoed back
    rep.check(r.headers.get("X-Request-ID") == rid, "X-Request-ID echoed", r.headers.get("X-Request-ID", ""))

    accounts = call("GET", "/api/v1/accounts/")
    acc = accounts.json() if accounts.status_code == 200 else []
    acc = acc.get("results", acc) if isinstance(acc, dict) else acc
    rep.check(accounts.status_code == 200, "GET /api/v1/accounts/", f"{len(acc)} connected")

    # media upload
    media_id = None
    if upload:
        r = call("POST", "/api/v1/media/", files={"file": ("smoke.jpg", tiny_jpeg(), "image/jpeg")},
                 data={"original_name": "smoke.jpg"})
        if rep.check(r.status_code == 201, "upload image", f"HTTP {r.status_code} {r.text[:120] if r.status_code != 201 else ''}"):
            m = r.json()
            media_id = m["id"]
            rep.check((m.get("width"), m.get("height")) == (64, 64), "server measured the image",
                      f"{m.get('width')}x{m.get('height')}")
        r = call("POST", "/api/v1/media/", files={"file": ("evil.jpg", b"<html>", "image/jpeg")})
        rep.check(r.status_code == 400, "non-image refused", f"HTTP {r.status_code}")
    else:
        rep.skip("upload image", "--no-upload")

    # draft post: create, edit, Arabic search, activity, delete
    caption = f"اختبار smoke {rid}"
    post_id = None
    if not acc:
        rep.skip("draft post round trip", "no connected account")
    else:
        body = {"caption": caption, "account_ids": [acc[0]["id"]]}
        r = call("POST", "/api/v1/posts/", json=body)
        if rep.check(r.status_code == 201, "create draft", f"HTTP {r.status_code} {r.text[:160] if r.status_code != 201 else ''}"):
            post_id = r.json()["id"]
            r = call("PATCH", f"/api/v1/posts/{post_id}/", json={"caption": caption + " ✓"})
            rep.check(r.status_code == 200, "edit draft", f"HTTP {r.status_code}")
            r = call("GET", f"/api/v1/posts/?q={quote('اختبار')}")
            found = r.status_code == 200 and any(
                p["id"] == post_id for p in (r.json().get("results", r.json()) if isinstance(r.json(), dict) else r.json()))
            rep.check(found, "Arabic search finds it (percent-encoded query)", f"HTTP {r.status_code}")
            r = call("GET", f"/api/v1/posts/{post_id}/activity/")
            names = [a.get("actor_name") for a in (r.json() if r.status_code == 200 else [])]
            rep.check(tokens.user_name in names, "activity shows user_name", f"{names[:3]}")

    # analytics with an offset date (the + must survive as %2B)
    since = time.strftime("%Y-%m-%dT00:00:00+02:00", time.gmtime(time.time() - 30 * 86400))
    r = call("GET", f"/api/v1/analytics/?from={quote(since)}")
    rep.check(r.status_code == 200, "analytics with +02:00 in the query", f"HTTP {r.status_code}")
    r = call("GET", f"/api/v1/analytics/export/?from={quote(since)}")
    rep.check(r.status_code == 200 and r.headers.get("Content-Type", "").startswith("text/csv"),
              "CSV export", f"HTTP {r.status_code}")

    # what must not be reachable with a tenant token
    r = call("POST", "/api/internal/tenants/1/suspend/")
    rep.check(r.status_code in (401, 403, 503), "internal API refuses a tenant token", f"HTTP {r.status_code}")

    # cleanup
    if post_id:
        r = call("DELETE", f"/api/v1/posts/{post_id}/")
        rep.check(r.status_code in (200, 204), "delete draft", f"HTTP {r.status_code}")
    if media_id:
        r = call("DELETE", f"/api/v1/media/{media_id}/")
        rep.check(r.status_code in (200, 204), "delete media", f"HTTP {r.status_code}")
    return rep


# ------------------------------------------------------------------ webhooks
def verify_webhook(headers: dict, body: bytes, secret: str, now: int | None = None,
                   tolerance: int = 300) -> tuple[bool, str]:
    """Same rules as Orqelo's receiver. Returns (ok, reason)."""
    h = {k.lower(): v for k, v in headers.items()}
    now = int(time.time()) if now is None else now
    candidates = [h.get("x-webhook-signature-v2", ""), h.get("x-webhook-signature-v2-previous", "")]
    valid = False
    for sig in filter(None, candidates):
        parts = dict(p.split("=", 1) for p in sig.split(",") if "=" in p)
        try:
            ts = int(parts.get("t", ""))
        except ValueError:
            continue
        if abs(now - ts) > tolerance:
            return False, "timestamp outside 5 minutes"
        mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(mac, parts.get("v2", "")):
            valid = True
            break
    if not valid:
        return False, "bad signature"
    try:
        payload = json.loads(body)
    except ValueError:
        return False, "body is not JSON"
    if str(payload.get("id")) != h.get("x-webhook-event-id"):
        return False, "X-Webhook-Event-Id doesn't match body id"
    if h.get("x-webhook-event-type") and h["x-webhook-event-type"] != payload.get("type"):
        return False, "X-Webhook-Event-Type doesn't match body type"
    if not isinstance(payload.get("tenant_id"), (int, str)):
        return False, "tenant_id missing"
    return True, "ok"


def serve_webhooks(port: int, secret: str):
    seen: set[str] = set()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            ok, why = verify_webhook(dict(self.headers), body, secret)
            if not ok:
                print(f"REJECT {why}", flush=True)
                self.send_response(401)
                self.end_headers()
                return
            p = json.loads(body)
            dup = p["id"] in seen
            seen.add(p["id"])
            print(f"{'DUP   ' if dup else 'OK    '}{p['type']:24} tenant={p['tenant_id']} "
                  f"{json.dumps(p.get('data', {}), ensure_ascii=False)[:200]}", flush=True)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    print(f"Listening on :{port} (Ctrl+C to stop)", flush=True)
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("api")
    a.add_argument("--base", required=True)
    a.add_argument("--secret", required=True, help="Orqelo SOCIAL_STUDIO_JWT_SECRET (= ORQELO_JWT_KEY here)")
    a.add_argument("--tenant", required=True, help="Orqelo tenant ID (sent as a number when numeric)")
    a.add_argument("--user", default="1")
    a.add_argument("--tz", default="")
    a.add_argument("--issuer", default="orqelo")
    a.add_argument("--audience", default="orqelo-social")
    a.add_argument("--no-upload", action="store_true", help="skip the media upload (no S3 write)")
    w = sub.add_parser("webhooks")
    w.add_argument("--port", type=int, default=9099)
    w.add_argument("--secret", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "webhooks":
        serve_webhooks(args.port, args.secret)
        return 0
    tenant = int(args.tenant) if args.tenant.isdigit() else args.tenant
    rep = run_api(args.base, TokenMaker(args.secret, tenant, user=args.user, tz=args.tz,
                                        issuer=args.issuer, audience=args.audience),
                  upload=not args.no_upload)
    rep.print()
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
