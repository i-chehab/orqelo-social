import base64
import hashlib
import hmac
import json
from datetime import timedelta
from unittest import mock
from urllib.parse import parse_qs

import pytest
import responses
from django.conf import settings
from django.utils import timezone

from apps.accounts import lifecycle
from apps.accounts.models import DataDeletionRequest, Platform, SocialAccount
from apps.events.models import WebhookEvent
from apps.posts.models import MediaAsset, Post, PostTarget
from apps.publishing import tasks as publishing
from apps.tenants import tasks as tenant_tasks
from apps.tenants.models import Tenant

from .conftest import make_token

pytestmark = pytest.mark.django_db
S = PostTarget.Status
KEY = "internal-key"


def acct(tenant, platform, ext, **kw):
    return SocialAccount.objects.create(tenant=tenant, platform=platform, external_id=ext,
                                        access_token=kw.pop("token", "AT"), **kw)


def graph(path):
    return f"https://graph.facebook.com/{settings.META_GRAPH_VERSION}/{path}"


@pytest.fixture
def tiktok_app(settings):
    settings.TIKTOK_CLIENT_KEY, settings.TIKTOK_CLIENT_SECRET = "CK", "CS"


# ---------------------------------------------------------------- disconnect
@responses.activate
def test_disconnect_tiktok_revokes_then_deletes(api, tenant, tiktok_app):
    a = acct(tenant, Platform.TIKTOK, "open1", token="TT-TOKEN")
    call = responses.post(lifecycle.TIKTOK_REVOKE_URL, json={})
    assert api().delete(f"/api/v1/accounts/{a.id}/").status_code == 204
    sent = parse_qs(call.calls[0].request.body)
    assert sent == {"client_key": ["CK"], "client_secret": ["CS"], "token": ["TT-TOKEN"]}
    assert not SocialAccount.objects.filter(id=a.id).exists()


@responses.activate
def test_youtube_revokes_refresh_token(tenant):
    a = acct(tenant, Platform.YOUTUBE, "UC1", refresh_token="RT")
    call = responses.post(lifecycle.GOOGLE_REVOKE_URL, status=200)
    assert lifecycle.revoke_remote(a) == "revoked"
    assert parse_qs(call.calls[0].request.body) == {"token": ["RT"]}


@responses.activate
def test_revoke_failure_still_disconnects(api, tenant, tiktok_app):
    a = acct(tenant, Platform.TIKTOK, "open1")
    responses.post(lifecycle.TIKTOK_REVOKE_URL, status=500)
    assert api().delete(f"/api/v1/accounts/{a.id}/").status_code == 204
    assert not SocialAccount.objects.filter(id=a.id).exists()


@responses.activate
def test_linkedin_not_revoked_remotely(tenant, li_account):
    assert lifecycle.disconnect(li_account) == "unsupported"
    assert len(responses.calls) == 0 and not SocialAccount.objects.exists()


@responses.activate
def test_same_identity_in_another_tenant_is_not_revoked(tenant, tiktok_app):
    a = acct(tenant, Platform.TIKTOK, "open1")
    other = Tenant.objects.create(external_id="t2")
    acct(other, Platform.TIKTOK, "open1")
    assert lifecycle.disconnect(a) == "shared"
    assert len(responses.calls) == 0


@responses.activate
def test_meta_person_revoked_once_with_user_token(tenant):
    fb = acct(tenant, Platform.FACEBOOK, "P1", secondary_token="USER-TOKEN",
              extra={"fb_user_id": "FBU1"})
    ig = acct(tenant, Platform.INSTAGRAM, "IG1", extra={"fb_user_id": "FBU1", "page_id": "P1"})
    call = responses.delete(graph("FBU1/permissions"), json={"success": True})
    out = lifecycle.disconnect_all([fb, ig])
    assert out == {"shared": 1, "revoked": 1}
    assert len(call.calls) == 1
    assert "access_token=USER-TOKEN" in call.calls[0].request.url
    assert not SocialAccount.objects.exists()


def test_disconnect_refused_while_publishing(api, tenant, ig_account):
    post = Post.objects.create(tenant=tenant, created_by="u1", caption="c")
    PostTarget.objects.create(post=post, account=ig_account, status=S.PUBLISHING)
    r = api().delete(f"/api/v1/accounts/{ig_account.id}/")
    assert r.status_code == 400 and r.json()["code"] == "account_busy"
    assert SocialAccount.objects.filter(id=ig_account.id).exists()


# ---------------------------------------------------------- Meta data deletion
def signed(data: dict, secret="SECRET") -> str:
    payload = base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(sig).decode().rstrip("=") + "." + payload


@pytest.fixture
def meta_secret(settings):
    settings.META_APP_SECRET = "SECRET"


def test_data_deletion_removes_that_persons_accounts(client, tenant, meta_secret, settings):
    settings.ORQELO_WEBHOOK_URL, settings.ORQELO_WEBHOOK_SECRET = "https://orq.test/hook", "s"
    other = Tenant.objects.create(external_id="t2")
    acct(tenant, Platform.FACEBOOK, "P1", extra={"fb_user_id": "FBU1"})
    acct(other, Platform.INSTAGRAM, "IG1", extra={"fb_user_id": "FBU1"})
    keep = acct(tenant, Platform.FACEBOOK, "P9", extra={"fb_user_id": "SOMEONE-ELSE"})
    with mock.patch("apps.events.webhooks.deliver_webhook.delay"):
        r = client.post("/oauth/meta/data-deletion",
                        {"signed_request": signed({"algorithm": "HMAC-SHA256", "user_id": "FBU1"})})
    assert r.status_code == 200
    body = r.json()
    req = DataDeletionRequest.objects.get(code=body["confirmation_code"])
    assert req.accounts_deleted == 2 and req.user_hash == hashlib.sha256(b"FBU1").hexdigest()
    assert body["url"].endswith(f"/oauth/meta/data-deletion/{req.code}")
    assert list(SocialAccount.objects.all()) == [keep]
    assert WebhookEvent.objects.filter(type="account.removed").count() == 2
    page = client.get(f"/oauth/meta/data-deletion/{req.code}")
    assert page.status_code == 200 and req.code in page.content.decode()


@pytest.mark.parametrize("sr", [
    signed({"algorithm": "HMAC-SHA256", "user_id": "FBU1"}, secret="WRONG"),
    signed({"algorithm": "none", "user_id": "FBU1"}),
    "garbage", "",
])
def test_data_deletion_rejects_bad_requests(client, tenant, meta_secret, sr):
    a = acct(tenant, Platform.FACEBOOK, "P1", extra={"fb_user_id": "FBU1"})
    assert client.post("/oauth/meta/data-deletion", {"signed_request": sr}).status_code == 400
    assert SocialAccount.objects.filter(id=a.id).exists()


def test_data_deletion_not_configured(client, settings):
    settings.META_APP_SECRET = ""
    assert client.post("/oauth/meta/data-deletion", {"signed_request": "x"}).status_code == 503


def test_unknown_status_code_404(client):
    assert client.get("/oauth/meta/data-deletion/nope").status_code == 404


# ------------------------------------------------------- tenant lifecycle API
@pytest.fixture
def internal(client, settings):
    settings.ORQELO_INTERNAL_KEY = KEY
    client.defaults["HTTP_AUTHORIZATION"] = f"Bearer {KEY}"
    return client


def test_internal_routes_closed_without_key(client, settings, tenant):
    settings.ORQELO_INTERNAL_KEY = ""
    r = client.post("/api/internal/tenants/t1/suspend/", HTTP_AUTHORIZATION="Bearer ")
    assert r.status_code == 503
    settings.ORQELO_INTERNAL_KEY = KEY
    r = client.post("/api/internal/tenants/t1/suspend/", HTTP_AUTHORIZATION="Bearer wrong")
    assert r.status_code in (401, 403)
    # a user's JWT is not the internal key
    r = client.post("/api/internal/tenants/t1/suspend/", HTTP_AUTHORIZATION=f"Bearer {make_token()}")
    assert r.status_code in (401, 403)
    assert Tenant.objects.get(external_id="t1").is_active


def test_suspend_blocks_users_and_publishing_resume_marks_missed(internal, api, tenant, ig_account):
    post = Post.objects.create(tenant=tenant, created_by="u1", caption="c")
    past = PostTarget.objects.create(post=post, account=ig_account, status=S.SCHEDULED,
                                     publish_at=timezone.now() - timedelta(minutes=1))
    assert internal.post("/api/internal/tenants/t1/suspend/").json()["active"] is False
    assert api().get("/api/v1/posts/").status_code == 401
    with mock.patch.object(publishing.publish_target, "delay") as delay:
        assert publishing.dispatch_due_targets() == 0
    delay.assert_not_called()

    r = internal.post("/api/internal/tenants/t1/resume/").json()
    assert r == {"tenant_id": "t1", "active": True, "missed": 1}
    past.refresh_from_db()
    assert past.status == S.FAILED and past.last_error.startswith("Missed")
    assert api().get("/api/v1/posts/").status_code == 200


def test_suspend_before_first_visit_creates_inactive_tenant(internal):
    internal.post("/api/internal/tenants/9001/suspend/")
    assert Tenant.objects.get(external_id="9001").is_active is False


@responses.activate
def test_delete_tenant_revokes_removes_files_and_rows(internal, tenant, tiktok_app, image):
    acct(tenant, Platform.TIKTOK, "open1")
    other = Tenant.objects.create(external_id="t2")
    survivor = acct(other, Platform.TIKTOK, "open2")
    responses.post(lifecycle.TIKTOK_REVOKE_URL, json={})
    with mock.patch.object(tenant_tasks.delete_tenant, "delay") as delay:
        assert internal.delete("/api/internal/tenants/t1/").status_code == 202
    delay.assert_called_once_with(tenant.id)
    assert not Tenant.objects.get(id=tenant.id).is_active

    with mock.patch("apps.posts.storage.delete") as rm:
        out = tenant_tasks.delete_tenant(tenant.id)
    rm.assert_called_once_with("t1/a.jpg")
    assert out["deleted"] and out["revokes"] == {"revoked": 1} and out["files"] == 1
    assert not Tenant.objects.filter(id=tenant.id).exists()
    assert not MediaAsset.objects.exists()
    assert list(SocialAccount.objects.all()) == [survivor]
    assert tenant_tasks.delete_tenant(tenant.id) == {"deleted": False}  # safe to re-run


def test_delete_skipped_if_resumed_meanwhile(tenant):
    assert tenant_tasks.delete_tenant(tenant.id) == {"deleted": False}  # still active
    assert Tenant.objects.filter(id=tenant.id).exists()


@responses.activate
def test_meta_connect_stores_user_id(api, settings):
    from apps.accounts.oauth import common

    settings.META_APP_ID, settings.META_APP_SECRET = "APPID", "SECRET"
    settings.ORQELO_RETURN_URL_HOSTS = ["localhost"]
    r = api().post("/api/v1/connect/meta/", {"return_url": "http://localhost:3000/x"}, format="json")
    state = parse_qs(r.json()["authorize_url"].split("?", 1)[1])["state"][0]
    responses.get(graph("oauth/access_token"), json={"access_token": "SHORT"})
    responses.get(graph("oauth/access_token"), json={"access_token": "LONG", "expires_in": 100})
    responses.get(graph("me"), json={"id": "FBU7"})
    responses.get(graph("me/accounts"), json={"data": [
        {"id": "P1", "name": "Acme", "access_token": "PT",
         "instagram_business_account": {"id": "IG1", "username": "acme"}}]})
    from apps.accounts.oauth import meta
    meta.complete_connect(common.read_state("meta", state), "CODE")
    assert {a.extra["fb_user_id"] for a in SocialAccount.objects.all()} == {"FBU7"}
