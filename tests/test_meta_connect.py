from urllib.parse import parse_qs, urlparse

import pytest
import responses
from django.conf import settings
from django.core import signing

from apps.accounts.oauth import common
from apps.accounts.models import Platform, SocialAccount
from apps.tenants.models import Tenant

pytestmark = pytest.mark.django_db
RETURN = "http://localhost:3000/social"


@pytest.fixture(autouse=True)
def meta_app(settings):
    settings.META_APP_ID = "APPID"
    settings.META_APP_SECRET = "SECRET"
    settings.META_LOGIN_CONFIG_ID = ""
    settings.ORQELO_RETURN_URL_HOSTS = ["localhost", "app.orqelo.com"]


def g(path):
    return f"https://graph.facebook.com/{settings.META_GRAPH_VERSION}/{path}"


def start(api, return_url=RETURN):
    return api().post("/api/v1/connect/meta/", {"return_url": return_url}, format="json")


def state_from(url):
    return parse_qs(urlparse(url).query)["state"][0]


def mock_meta(pages):
    responses.get(g("oauth/access_token"), json={"access_token": "SHORT"})
    responses.get(g("oauth/access_token"), json={"access_token": "LONG", "expires_in": 5183944})
    responses.get(g("me"), json={"id": "FBU1"})
    return responses.get(g("me/accounts"), json={"data": pages})


PAGES = [
    {"id": "P1", "name": "Acme", "access_token": "PT1",
     "instagram_business_account": {"id": "IG1", "username": "acme"}},
    {"id": "P2", "name": "Acme Two", "access_token": "PT2"},
]


def test_start_returns_dialog_url(api):
    r = start(api)
    assert r.status_code == 200
    url = urlparse(r.json()["authorize_url"])
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert url.netloc == "www.facebook.com" and url.path.endswith("/dialog/oauth")
    assert q["client_id"] == "APPID" and q["response_type"] == "code"
    assert "pages_manage_posts" in q["scope"] and "instagram_content_publish" in q["scope"]
    st = common.read_state("meta", q["state"])
    assert st["ret"] == RETURN and st["uid"] == "u1"


def test_start_uses_config_id_when_set(api, settings):
    settings.META_LOGIN_CONFIG_ID = "CFG1"
    q = parse_qs(urlparse(start(api).json()["authorize_url"]).query)
    assert q["config_id"] == ["CFG1"] and "scope" not in q


@pytest.mark.parametrize("bad", [
    "https://evil.com/x", "http://app.orqelo.com/x", "javascript:alert(1)",
])
def test_start_rejects_return_url(api, bad):
    assert start(api, bad).status_code == 400


def test_start_503_without_app_config(api, settings):
    settings.META_APP_SECRET = ""
    assert start(api).status_code == 503


@responses.activate
def test_callback_saves_pages_and_instagram(api, client):
    state = state_from(start(api).json()["authorize_url"])
    accounts = mock_meta(PAGES)

    r = client.get("/oauth/meta/callback", {"code": "CODE", "state": state})

    assert r.status_code == 302
    loc = urlparse(r["Location"])
    assert loc.netloc == "localhost:3000"
    assert parse_qs(loc.query) == {"meta": ["connected"], "count": ["3"]}

    tenant = Tenant.objects.get(external_id="t1")
    fb = SocialAccount.objects.get(tenant=tenant, platform=Platform.FACEBOOK, external_id="P1")
    ig = SocialAccount.objects.get(tenant=tenant, platform=Platform.INSTAGRAM, external_id="IG1")
    assert fb.access_token == "PT1" and ig.access_token == "PT1"
    # long-lived user token kept (encrypted) for Facebook video uploads
    assert fb.secondary_token == "LONG" and "secondary_expires_at" in fb.extra
    assert ig.secondary_token == ""
    assert ig.extra["page_id"] == "P1" and ig.display_name == "acme"
    assert SocialAccount.objects.filter(tenant=tenant).count() == 3
    # pages listed with the long-lived user token
    assert "access_token=LONG" in accounts.calls[0].request.url
    exchange = responses.calls[1].request.url
    assert "grant_type=fb_exchange_token" in exchange and "fb_exchange_token=SHORT" in exchange


@responses.activate
def test_reconnect_reactivates_and_updates_token(api, client, tenant):
    SocialAccount.objects.create(
        tenant=tenant, platform=Platform.FACEBOOK, external_id="P1", access_token="OLD",
        status=SocialAccount.Status.NEEDS_REAUTH,
    )
    state = state_from(start(api).json()["authorize_url"])
    mock_meta(PAGES[:1])
    client.get("/oauth/meta/callback", {"code": "CODE", "state": state})
    fb = SocialAccount.objects.get(platform=Platform.FACEBOOK, external_id="P1")
    assert fb.status == SocialAccount.Status.ACTIVE and fb.access_token == "PT1"


@responses.activate
def test_callback_follows_paging(api, client):
    state = state_from(start(api).json()["authorize_url"])
    responses.get(g("oauth/access_token"), json={"access_token": "SHORT"})
    responses.get(g("oauth/access_token"), json={"access_token": "LONG"})
    nxt = "https://graph.facebook.com/v26.0/me/accounts?after=X&access_token=LONG"
    responses.get(g("me/accounts"), json={"data": [PAGES[1]], "paging": {"next": nxt}})
    responses.get(g("me/accounts"), json={"data": [{"id": "P3", "access_token": "PT3"}]})
    r = client.get("/oauth/meta/callback", {"code": "CODE", "state": state})
    assert parse_qs(urlparse(r["Location"]).query)["count"] == ["2"]
    assert responses.calls[-1].request.url.count("access_token=") == 1


@responses.activate
def test_callback_no_pages(api, client):
    state = state_from(start(api).json()["authorize_url"])
    mock_meta([])
    r = client.get("/oauth/meta/callback", {"code": "CODE", "state": state})
    assert parse_qs(urlparse(r["Location"]).query) == {"meta": ["error"], "reason": ["no_pages"]}


@responses.activate
def test_callback_exchange_failure(api, client):
    state = state_from(start(api).json()["authorize_url"])
    responses.get(g("oauth/access_token"), status=400,
                  json={"error": {"code": 100, "message": "Invalid verification code"}})
    r = client.get("/oauth/meta/callback", {"code": "BAD", "state": state})
    assert "reason=token_exchange_failed" in r["Location"]
    assert not SocialAccount.objects.exists()


def test_callback_user_denied(api, client):
    state = state_from(start(api).json()["authorize_url"])
    r = client.get("/oauth/meta/callback",
                   {"error": "access_denied", "error_reason": "user_denied", "state": state})
    assert r.status_code == 302 and "reason=user_denied" in r["Location"]


def test_callback_rejects_tampered_state(client):
    forged = signing.dumps({"tid": 1, "uid": "x", "ret": "https://evil.com"}, salt="other")
    r = client.get("/oauth/meta/callback", {"code": "C", "state": forged})
    assert r.status_code == 400 and not r.has_header("Location")


def test_callback_rejects_expired_state(api, client, monkeypatch):
    state = state_from(start(api).json()["authorize_url"])
    monkeypatch.setattr(common, "STATE_MAX_AGE", -1)
    assert client.get("/oauth/meta/callback", {"code": "C", "state": state}).status_code == 400


def test_meta_state_rejected_by_linkedin_callback(api, client):
    state = state_from(start(api).json()["authorize_url"])
    assert client.get("/oauth/linkedin/callback", {"code": "C", "state": state}).status_code == 400


def test_unknown_provider_404(api, client):
    assert api().post("/api/v1/connect/myspace/", {"return_url": RETURN},
                      format="json").status_code == 404
    assert client.get("/oauth/myspace/callback").status_code == 404
