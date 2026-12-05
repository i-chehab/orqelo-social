"""The smoke kit (scripts/orqelo_smoke.py) passes against this code base, so a
failure on staging means the deployment, not the kit."""
import importlib.util
import json
import pathlib
import sys
import time
from unittest import mock

import pytest
from django.conf import settings

from apps.accounts.models import Platform, SocialAccount
from apps.events.models import WebhookEvent
from apps.events.webhooks import headers_for
from apps.tenants.models import Tenant

spec = importlib.util.spec_from_file_location(
    "orqelo_smoke", pathlib.Path(__file__).parent.parent / "scripts" / "orqelo_smoke.py")
smoke = importlib.util.module_from_spec(spec)
sys.modules["orqelo_smoke"] = smoke
spec.loader.exec_module(smoke)


@pytest.mark.django_db(transaction=True)
def test_api_walk_passes(live_server):
    t = Tenant.objects.create(external_id="4242", name="Smoke")
    SocialAccount.objects.create(tenant=t, platform=Platform.LINKEDIN, external_id="urn:li:person:s",
                                 display_name="Smoke LI", access_token="x")
    cfg = settings.ORQELO_JWT
    maker = smoke.TokenMaker(cfg["KEY"], 4242, user="7", tz="Asia/Beirut",
                             issuer=cfg["ISSUER"], audience=cfg["AUDIENCE"])
    with mock.patch("apps.posts.storage.upload", return_value=("4242/s.jpg", "https://cdn/s.jpg")), \
         mock.patch("apps.posts.storage.delete"):
        rep = smoke.run_api(live_server.url, maker)
    rep.print()
    assert not rep.failed, [r for r in rep.rows if r[0] == "FAIL"]
    assert sum(1 for r in rep.rows if r[0] == "PASS") >= 20
    assert not any(r[0] == "SKIP" for r in rep.rows)


def test_token_shape_matches_orqelo():
    c = smoke.TokenMaker("s" * 32, 42, tz="Asia/Beirut").claims()
    assert c["sub"] == "1" and c["tid"] == 42 and c["aud"] == ["orqelo-social"]
    assert c["exp"] - c["iat"] == 60 and c["limits"] == {}
    assert "tz" not in smoke.TokenMaker("s" * 32, 42).claims()


@pytest.mark.django_db
def test_webhook_verifier_accepts_what_we_send(settings, tenant):
    settings.ORQELO_WEBHOOK_SECRET = "a" * 32
    settings.ORQELO_WEBHOOK_SECRET_PREVIOUS = ""
    tenant.external_id = "42"
    tenant.save()
    ev = WebhookEvent.objects.create(tenant=tenant, type="post_target.failed", data={"error": "x"})
    body = json.dumps(ev.payload(), separators=(",", ":")).encode()
    h = headers_for(ev, body)
    assert smoke.verify_webhook(h, body, "a" * 32) == (True, "ok")
    assert smoke.verify_webhook(h, body + b" ", "a" * 32)[1] == "bad signature"
    assert smoke.verify_webhook(h, body, "b" * 32)[1] == "bad signature"
    assert smoke.verify_webhook({**h, "X-Webhook-Event-Id": "other"}, body, "a" * 32)[0] is False
    assert smoke.verify_webhook(h, body, "a" * 32, now=int(time.time()) + 600)[1] == "timestamp outside 5 minutes"
    # during rotation only the previous header may carry the secret Orqelo still has
    settings.ORQELO_WEBHOOK_SECRET, settings.ORQELO_WEBHOOK_SECRET_PREVIOUS = "n" * 32, "a" * 32
    h = headers_for(ev, body)
    assert smoke.verify_webhook(h, body, "a" * 32) == (True, "ok")
