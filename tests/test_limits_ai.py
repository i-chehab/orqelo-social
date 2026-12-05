import json
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
import responses
from django.utils import timezone

from apps.accounts.models import Platform, SocialAccount
from apps.ai.llm import ANTHROPIC_URL
from apps.ai.models import AIUsage
from apps.posts.models import PostTarget
from apps.tenants.models import Tenant

from .conftest import make_token

pytestmark = pytest.mark.django_db
LIMITS = {"accounts": 2, "posts_per_month": 3, "ai_captions_per_month": 1}


def client_with(client, tenant_id="t1", limits=LIMITS):
    client.defaults["HTTP_AUTHORIZATION"] = f"Bearer {make_token(tenant_id, limits=limits)}"
    return client


def soon(days=1):
    return (timezone.now() + timedelta(days=days)).isoformat()


# ---------------------------------------------------------------- limits
def test_limits_synced_from_token(client):
    c = client_with(client)
    c.get("/api/v1/posts/")
    assert Tenant.objects.get(external_id="t1").limits == LIMITS
    body = c.get("/api/v1/usage/").json()
    assert body["accounts"] == {"used": 0, "limit": 2}
    assert body["ai_captions_per_month"]["limit"] == 1


def test_no_limits_means_unlimited(api):
    body = api().get("/api/v1/usage/").json()
    assert body["posts_per_month"]["limit"] is None


def test_manual_account_off_by_default(client, settings):
    settings.ALLOW_MANUAL_ACCOUNTS = False
    r = client_with(client).post("/api/v1/accounts/", {"platform": "facebook", "external_id": "p1",
                                                       "access_token": "x"}, content_type="application/json")
    assert r.status_code == 403


def test_manual_account_limit(client, settings):
    settings.ALLOW_MANUAL_ACCOUNTS = True
    c = client_with(client)
    for i in range(2):
        r = c.post("/api/v1/accounts/", {"platform": "facebook", "external_id": f"p{i}",
                                         "access_token": "x"}, content_type="application/json")
        assert r.status_code == 201
    r = c.post("/api/v1/accounts/", {"platform": "facebook", "external_id": "p9",
                                     "access_token": "x"}, content_type="application/json")
    assert r.status_code == 400 and "2 connected accounts" in r.json()["detail"]


@responses.activate
def test_oauth_connect_skips_new_accounts_over_limit(client, settings):
    settings.META_APP_ID, settings.META_APP_SECRET = "A", "S"
    settings.ORQELO_RETURN_URL_HOSTS = ["localhost"]
    c = client_with(client)
    url = c.post("/api/v1/connect/meta/", {"return_url": "http://localhost:3000/a"},
                 content_type="application/json").json()["authorize_url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    g = f"https://graph.facebook.com/{settings.META_GRAPH_VERSION}"
    responses.get(f"{g}/oauth/access_token", json={"access_token": "S"})
    responses.get(f"{g}/oauth/access_token", json={"access_token": "L"})
    responses.get(f"{g}/me/accounts", json={"data": [
        {"id": "P1", "name": "One", "access_token": "t1",
         "instagram_business_account": {"id": "IG1", "username": "one"}},
        {"id": "P2", "name": "Two", "access_token": "t2"},
    ]})
    r = client.get("/oauth/meta/callback", {"code": "C", "state": state})
    q = parse_qs(urlparse(r["Location"]).query)
    assert q == {"meta": ["connected"], "count": ["2"], "skipped": ["1"]}
    assert SocialAccount.objects.count() == 2


def test_monthly_post_limit(client, ig_account, image):
    # ig_account belongs to tenant t1 (created by fixture); limits come from the token
    c = client_with(client)
    payload = {"account_ids": [ig_account.id], "media_ids": [image.id], "format": "feed"}
    when = (timezone.now() + timedelta(days=40)).replace(day=10).isoformat()
    for _ in range(3):
        r = c.post("/api/v1/posts/", {**payload, "scheduled_at": when}, content_type="application/json")
        assert r.status_code == 201
    r = c.post("/api/v1/posts/", {**payload, "scheduled_at": when}, content_type="application/json")
    assert r.status_code == 400 and "3 posts per month" in r.json()["detail"]
    # drafts don't count, and editing an already counted post doesn't double count
    assert c.post("/api/v1/posts/", payload, content_type="application/json").status_code == 201
    pid = PostTarget.objects.filter(status="scheduled").first().post_id
    r = c.patch(f"/api/v1/posts/{pid}/", {"caption": "edit", "scheduled_at": when},
                content_type="application/json")
    assert r.status_code == 200, r.json()


# ------------------------------------------------------------- AI captions
@pytest.fixture
def ai_on(settings):
    settings.ANTHROPIC_API_KEY = "sk-test"
    settings.AI_CAPTIONS_MODEL = "test-model"


def anthropic_reply(text):
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "test-model",
            "content": [{"type": "text", "text": text}],
            "usage": {"input_tokens": 120, "output_tokens": 80}}


@responses.activate
def test_captions_variants(api, ai_on):
    call = responses.post(ANTHROPIC_URL, json=anthropic_reply(
        '```json\n{"instagram": {"caption": "IG text #coffee"}, '
        '"youtube": {"title": "' + "T" * 120 + '", "caption": "YT desc"}}\n```'))
    r = api().post("/api/v1/ai/captions/", {
        "caption": "شتوية جديدة بالقهوة", "platforms": ["instagram", "youtube"], "format": "reel",
    }, format="json")
    assert r.status_code == 200, r.json()
    v = r.json()["variants"]
    assert v["instagram"] == {"caption": "IG text #coffee"}
    assert v["youtube"]["caption"] == "YT desc" and len(v["youtube"]["title"]) == 100

    req = call.calls[0].request
    assert req.headers["x-api-key"] == "sk-test" and req.headers["anthropic-version"] == "2023-06-01"
    sent = json.loads(req.body)
    assert sent["model"] == "test-model"
    assert "شتوية جديدة بالقهوة" in sent["messages"][0]["content"]
    assert "Never invent" in sent["system"]
    u = AIUsage.objects.get()
    assert (u.input_tokens, u.output_tokens, u.model) == (120, 80, "test-model")


@responses.activate
def test_captions_bad_json_is_502_and_not_counted(api, ai_on):
    responses.post(ANTHROPIC_URL, json=anthropic_reply("Sure! Here are your captions."))
    r = api().post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["tiktok"]}, format="json")
    assert r.status_code == 502 and not AIUsage.objects.exists()


@responses.activate
def test_captions_missing_platform_is_502(api, ai_on):
    responses.post(ANTHROPIC_URL, json=anthropic_reply('{"instagram": {"caption": "a"}}'))
    r = api().post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["instagram", "linkedin"]},
                   format="json")
    assert r.status_code == 502


@responses.activate
def test_captions_provider_busy_is_503(api, ai_on):
    responses.post(ANTHROPIC_URL, status=529, json={"type": "error"})
    r = api().post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["tiktok"]}, format="json")
    assert r.status_code == 503 and "busy" in r.json()["detail"]


def test_captions_not_configured_is_503(api, settings):
    settings.ANTHROPIC_API_KEY = ""
    r = api().post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["tiktok"]}, format="json")
    assert r.status_code == 503


@responses.activate
def test_captions_monthly_limit(client, ai_on):
    responses.post(ANTHROPIC_URL, json=anthropic_reply('{"tiktok": {"caption": "a"}}'))
    c = client_with(client)
    body = {"caption": "x", "platforms": ["tiktok"]}
    assert c.post("/api/v1/ai/captions/", body, content_type="application/json").status_code == 200
    r = c.post("/api/v1/ai/captions/", body, content_type="application/json")
    assert r.status_code == 403 and r.json()["code"] == "ai_captions_per_month"


def test_per_account_caption_overrides(api, ig_account, image, tenant):
    fb = SocialAccount.objects.create(tenant=tenant, platform=Platform.FACEBOOK, external_id="P",
                                      access_token="t")
    r = api().post("/api/v1/posts/", {
        "caption": "main", "account_ids": [ig_account.id, fb.id], "media_ids": [image.id],
        "target_captions": {str(ig_account.id): "IG version"},
    }, format="json")
    assert r.status_code == 201
    by_acc = {t["account"]: t["caption_override"] for t in r.json()["targets"]}
    assert by_acc == {ig_account.id: "IG version", fb.id: ""}
    pid = r.json()["id"]
    api().patch(f"/api/v1/posts/{pid}/", {"target_captions": {str(fb.id): "FB version"}}, format="json")
    t = {t.account_id: t for t in PostTarget.objects.filter(post_id=pid)}
    assert t[fb.id].caption == "FB version" and t[ig_account.id].caption == "main"


# ------------------------------------------------------- Orqelo LLM provider
ORQ_AI = "https://api.orqelo.test/api/internal/social-studio/ai/caption"


@pytest.fixture
def orqelo_ai(settings):
    settings.AI_PROVIDER = "orqelo"
    settings.ORQELO_AI_URL = ORQ_AI
    settings.ORQELO_AI_KEY = "orq-key"
    settings.ANTHROPIC_API_KEY = ""


@responses.activate
def test_orqelo_provider_sends_tenant_and_request_id(client, orqelo_ai):
    call = responses.post(ORQ_AI, json={"data": {
        "content": '{"tiktok": {"caption": "hey"}}', "model": "routed-model",
        "usage": {"prompt_tokens": 50, "completion_tokens": 20}}})
    client.defaults["HTTP_AUTHORIZATION"] = f"Bearer {make_token('4821')}"
    r = client.post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["tiktok"]},
                    content_type="application/json", HTTP_X_REQUEST_ID="orq-req-1")
    assert r.status_code == 200, r.json()
    assert r.json()["variants"]["tiktok"] == {"caption": "hey"}
    h = call.calls[0].request.headers
    assert h["Authorization"] == "Bearer orq-key" and h["X-Tenant-ID"] == "4821"
    assert h["X-Request-ID"] == "orq-req-1"
    assert "model" not in json.loads(call.calls[0].request.body)
    u = AIUsage.objects.get()
    assert (u.model, u.input_tokens, u.output_tokens) == ("routed-model", 50, 20)


@responses.activate
def test_orqelo_provider_budget_and_bad_reply(api, orqelo_ai):
    responses.post(ORQ_AI, status=402, json={"error": {"code": 3001}})
    r = api().post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["tiktok"]}, format="json")
    assert r.status_code == 503 and "budget" in r.json()["detail"]
    responses.replace(responses.POST, ORQ_AI, status=403, json={"error": {}})
    r = api().post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["tiktok"]}, format="json")
    assert r.status_code == 503 and "turned on" in r.json()["detail"]
    responses.replace(responses.POST, ORQ_AI, json={"unexpected": True})
    r = api().post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["tiktok"]}, format="json")
    assert r.status_code == 503 and not AIUsage.objects.exists()


def test_orqelo_provider_never_calls_for_tenant_zero(orqelo_ai):
    from apps.ai.llm import LLMUnavailable, complete
    with pytest.raises(LLMUnavailable):
        complete("s", "u", tenant_id="0")


# ------------------------------------------------------------- OpenAI provider
@pytest.fixture
def openai_ai(settings):
    settings.AI_PROVIDER = "openai"
    settings.OPENAI_API_KEY = "sk-oa"
    settings.OPENAI_BASE_URL = "https://api.openai.com/v1"
    settings.OPENAI_MAX_TOKENS_PARAM = "max_completion_tokens"
    settings.AI_CAPTIONS_MODEL = "oa-model"
    settings.ANTHROPIC_API_KEY = ""


def openai_reply(text, finish="stop"):
    return {"id": "chatcmpl-1", "object": "chat.completion", "model": "oa-model-2026",
            "choices": [{"index": 0, "finish_reason": finish,
                         "message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": 70, "completion_tokens": 30, "total_tokens": 100}}


@responses.activate
def test_openai_provider(api, openai_ai):
    call = responses.post("https://api.openai.com/v1/chat/completions",
                          json=openai_reply('{"tiktok": {"caption": "hey"}}'))
    r = api().post("/api/v1/ai/captions/", {"caption": "قهوة", "platforms": ["tiktok"]}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["variants"]["tiktok"] == {"caption": "hey"}
    req = call.calls[0].request
    assert req.headers["Authorization"] == "Bearer sk-oa"
    sent = json.loads(req.body)
    assert sent["model"] == "oa-model" and sent["max_completion_tokens"] > 0 and "max_tokens" not in sent
    assert sent["messages"][0]["role"] == "developer" and "Never invent" in sent["messages"][0]["content"]
    assert sent["messages"][1] == {"role": "user", "content": sent["messages"][1]["content"]}
    assert "قهوة" in sent["messages"][1]["content"]
    u = AIUsage.objects.get()
    assert (u.model, u.input_tokens, u.output_tokens) == ("oa-model-2026", 70, 30)


@responses.activate
def test_openai_compatible_service(api, openai_ai, settings):
    settings.OPENAI_BASE_URL = "https://llm.example.test/v1/"
    settings.OPENAI_MAX_TOKENS_PARAM = "max_tokens"
    call = responses.post("https://llm.example.test/v1/chat/completions",
                          json=openai_reply('{"tiktok": {"caption": "hey"}}'))
    r = api().post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["tiktok"]}, format="json")
    assert r.status_code == 200, r.json()
    sent = json.loads(call.calls[0].request.body)
    assert sent["messages"][0]["role"] == "system"
    assert sent["max_tokens"] > 0 and "max_completion_tokens" not in sent


@responses.activate
def test_openai_errors(api, openai_ai):
    url = "https://api.openai.com/v1/chat/completions"
    responses.post(url, status=429, json={"error": {}})
    r = api().post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["tiktok"]}, format="json")
    assert r.status_code == 503 and "busy" in r.json()["detail"]
    responses.replace(responses.POST, url, json=openai_reply("", finish="length"))
    r = api().post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["tiktok"]}, format="json")
    assert r.status_code == 503 and "ran out of room" in r.json()["detail"]
    responses.replace(responses.POST, url, json={"choices": []})
    r = api().post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["tiktok"]}, format="json")
    assert r.status_code == 503 and not AIUsage.objects.exists()


def test_openai_not_configured(api, openai_ai, settings):
    settings.OPENAI_API_KEY = ""
    r = api().post("/api/v1/ai/captions/", {"caption": "x", "platforms": ["tiktok"]}, format="json")
    assert r.status_code == 503
