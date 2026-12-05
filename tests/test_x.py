import base64
import hashlib
import json
from datetime import timedelta
from unittest import mock
from urllib.parse import parse_qs, urlparse

import pytest
import responses
from django.utils import timezone

from apps.accounts import lifecycle
from apps.accounts.models import Platform, SocialAccount
from apps.posts.models import MediaAsset, Post, PostMedia, PostTarget
from apps.publishing import tasks
from apps.publishing.adapters import AuthError, PermanentError, RetryableError
from apps.publishing.adapters.x import API, MB, SEGMENT, XAdapter, has_link, weighted_length

pytestmark = pytest.mark.django_db
TOKEN_URL = "https://api.x.com/2/oauth2/token"
RETURN = "http://localhost:3000/social"


@pytest.fixture
def x_app(settings):
    settings.X_CLIENT_ID = "CID"
    settings.X_CLIENT_SECRET = "CSEC"
    settings.X_MAX_CHARS = 280
    settings.X_ALLOW_LINKS = True
    settings.ORQELO_RETURN_URL_HOSTS = ["localhost"]


@pytest.fixture
def xa(tenant, x_app):
    return SocialAccount.objects.create(
        tenant=tenant, platform=Platform.X, external_id="42", display_name="@acme",
        access_token="XT", refresh_token="XR", extra={"username": "acme"},
        token_expires_at=timezone.now() + timedelta(hours=2),
    )


@pytest.fixture
def fake_storage():
    with mock.patch("apps.posts.storage.read_bytes",
                    side_effect=lambda key, first=None, last=None: b"x" * (last - first + 1)) as m:
        yield m


def target_for(tenant, account, media=(), caption="Hello from Sidon", fmt="feed", options=None):
    post = Post.objects.create(tenant=tenant, created_by="u1", format=fmt, caption=caption)
    for i, a in enumerate(media):
        PostMedia.objects.create(post=post, asset=a, position=i, alt_text="a cup" if i == 0 else "")
    return PostTarget.objects.create(post=post, account=account, options=options or {})


def img(tenant, name="a.jpg", mime="image/jpeg", size=200_000):
    return MediaAsset.objects.create(tenant=tenant, kind="image", storage_key=f"t1/{name}", mime_type=mime,
                                     public_url=f"https://cdn/{name}", size_bytes=size, original_name=name)


# ------------------------------------------------------------- counting
@pytest.mark.parametrize("text,n", [
    ("hello", 5),
    ("مرحبا بكم", 9),                      # Arabic weighs 1
    ("日本", 4),                            # CJK weighs 2
    ("see https://example.com/a/very/long/path?x=1 now", 4 + 23 + 4),
    ("☕️", 2),                              # emoji 2, variation selector free
])
def test_weighted_length(text, n):
    assert weighted_length(text) == n


def test_has_link():
    assert has_link("go to www.acme.com") and has_link("acme.lb/menu") and not has_link("e.g. this")


# ------------------------------------------------------------- validation
def test_validate_rules(tenant, xa, image, video, settings):
    v = XAdapter(xa).validate
    with pytest.raises(PermanentError, match="no stories"):
        v(target_for(tenant, xa, [video], fmt="reel"))
    with pytest.raises(PermanentError, match="280 characters; this is 300"):
        v(target_for(tenant, xa, caption="a" * 300))
    with pytest.raises(PermanentError, match="1 video or 1 GIF"):
        v(target_for(tenant, xa, [video, image], fmt="carousel"))
    with pytest.raises(PermanentError, match="up to 4"):
        v(target_for(tenant, xa, [img(tenant, f"{i}.jpg") for i in range(5)], fmt="carousel"))
    with pytest.raises(PermanentError, match="up to 5 MB"):
        v(target_for(tenant, xa, [img(tenant, size=6 * MB)]))
    v(target_for(tenant, xa, [img(tenant, "g.gif", "image/gif", 12 * MB)]))  # GIFs up to 15 MB
    settings.X_ALLOW_LINKS = False
    with pytest.raises(PermanentError, match="Links aren't allowed"):
        v(target_for(tenant, xa, caption="menu: https://acme.com"))
    settings.X_MAX_CHARS = 4000
    settings.X_ALLOW_LINKS = True
    v(target_for(tenant, xa, caption="a" * 300))


# ------------------------------------------------------------- publishing
def _upload_mocks(media_id="M1", processing=None):
    responses.post(f"{API}/media/upload/initialize", json={"data": {"id": media_id, "media_key": "k"}})
    app = responses.post(f"{API}/media/upload/{media_id}/append", json={"data": {"expires_at": 1}})
    fin = {"data": {"id": media_id}}
    if processing:
        fin["data"]["processing_info"] = processing
    responses.post(f"{API}/media/upload/{media_id}/finalize", json=fin)
    return app


@responses.activate
def test_text_post(tenant, xa):
    tw = responses.post(f"{API}/tweets", json={"data": {"id": "1800", "text": "x"}}, status=201)
    res = XAdapter(xa).publish(target_for(tenant, xa, options={"ai_generated": True}))
    assert res.status == "published" and res.external_url == "https://x.com/acme/status/1800"
    assert json.loads(tw.calls[0].request.body) == {"text": "Hello from Sidon", "made_with_ai": True}
    assert tw.calls[0].request.headers["Authorization"] == "Bearer XT"


@responses.activate
def test_image_post_with_alt_text(tenant, xa, fake_storage):
    a = img(tenant, size=SEGMENT + 10)
    append = _upload_mocks()
    meta = responses.post(f"{API}/media/metadata", json={"data": {}})
    tw = responses.post(f"{API}/tweets", json={"data": {"id": "1801"}}, status=201)
    t = target_for(tenant, xa, [a])
    res = XAdapter(xa).publish(t)
    assert res.status == "published"
    assert len(append.calls) == 2  # two segments
    assert b'name="segment_index"\r\n\r\n1' in append.calls[1].request.body
    init = json.loads(responses.calls[0].request.body)
    assert init == {"media_type": "image/jpeg", "total_bytes": SEGMENT + 10, "media_category": "tweet_image"}
    assert json.loads(meta.calls[0].request.body) == {"id": "M1", "metadata": {"alt_text": {"text": "a cup"}}}
    assert json.loads(tw.calls[0].request.body)["media"] == {"media_ids": ["M1"]}


@responses.activate
def test_video_polls_then_posts_without_reuploading(tenant, xa, video, fake_storage):
    video.size_bytes = 3 * MB
    video.save()
    _upload_mocks("V1", {"state": "pending", "check_after_secs": 7})
    t = target_for(tenant, xa, [video])
    res = XAdapter(xa).publish(t)
    assert res.status == "processing" and res.retry_in == 7
    assert json.loads(responses.calls[0].request.body)["media_category"] == "tweet_video"

    responses.reset()
    responses.get(f"{API}/media/upload", json={"data": {"processing_info": {"state": "succeeded"}}})
    tw = responses.post(f"{API}/tweets", json={"data": {"id": "1802"}}, status=201)
    t.state = res.state
    res2 = XAdapter(xa).publish(t)
    assert res2.status == "published" and len(tw.calls) == 1
    assert "command=STATUS" in responses.calls[0].request.url
    assert not any("initialize" in c.request.url for c in responses.calls)


@responses.activate
def test_video_processing_failed(tenant, xa, video, fake_storage):
    video.size_bytes = MB
    video.save()
    _upload_mocks("V2", {"state": "failed"})
    with pytest.raises(PermanentError, match="couldn't process"):
        XAdapter(xa).publish(target_for(tenant, xa, [video]))


@responses.activate
def test_already_posted_state_never_reposts(tenant, xa):
    t = target_for(tenant, xa)
    t.state = {"tweet_id": "1803"}
    assert XAdapter(xa).publish(t).external_post_id == "1803"
    assert not responses.calls


@pytest.mark.parametrize("status,body,exc,msg", [
    (401, {"title": "Unauthorized"}, AuthError, "Unauthorized"),
    (429, {"title": "Too Many Requests"}, RetryableError, "429"),
    (402, {"title": "Payment Required", "detail": "Your enrolled account does not have any credits"}, RetryableError, "credits are used up"),
    (403, {"detail": "You are not allowed to create a Tweet with duplicate content."}, PermanentError, "may already be posted"),
    (400, {"errors": [{"message": "Invalid media"}]}, PermanentError, "Invalid media"),
])
@responses.activate
def test_errors(tenant, xa, status, body, exc, msg):
    responses.post(f"{API}/tweets", json=body, status=status)
    with pytest.raises(exc, match=msg):
        XAdapter(xa).publish(target_for(tenant, xa))


@responses.activate
def test_expired_token_refreshes_first(tenant, xa):
    xa.token_expires_at = timezone.now() - timedelta(minutes=1)
    xa.save()
    tok = responses.post(TOKEN_URL, json={"access_token": "XT2", "refresh_token": "XR2", "expires_in": 7200,
                                          "scope": "tweet.write"})
    tw = responses.post(f"{API}/tweets", json={"data": {"id": "1804"}}, status=201)
    XAdapter(xa).publish(target_for(tenant, xa))
    xa.refresh_from_db()
    assert (xa.access_token, xa.refresh_token) == ("XT2", "XR2")
    sent = parse_qs(tok.calls[0].request.body)
    assert sent["grant_type"] == ["refresh_token"] and sent["refresh_token"] == ["XR"]
    assert tok.calls[0].request.headers["Authorization"] == "Basic " + base64.b64encode(b"CID:CSEC").decode()
    assert tw.calls[0].request.headers["Authorization"] == "Bearer XT2"


@responses.activate
def test_revoked_refresh_flags_account(tenant, xa):
    xa.token_expires_at = timezone.now() - timedelta(minutes=1)
    xa.save()
    responses.post(TOKEN_URL, json={"error": "invalid_request"}, status=400)
    t = target_for(tenant, xa)
    t.status = PostTarget.Status.QUEUED
    t.publish_at = timezone.now()
    t.save()
    tasks.publish_target(t.id)
    t.refresh_from_db()
    xa.refresh_from_db()
    assert t.status == "failed" and xa.status == SocialAccount.Status.NEEDS_REAUTH


# ------------------------------------------------------------- connect
def start(api):
    r = api().post("/api/v1/connect/x/", {"return_url": RETURN}, format="json")
    assert r.status_code == 200, r.content
    return r.json()["authorize_url"]


def test_connect_start_uses_pkce(api, x_app):
    url = urlparse(start(api))
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert url.netloc == "x.com" and url.path == "/i/oauth2/authorize"
    assert q["client_id"] == "CID" and q["code_challenge_method"] == "S256"
    assert q["scope"] == "tweet.read tweet.write users.read media.write offline.access"
    assert "verifier" not in q["state"] and len(q["code_challenge"]) == 43


@responses.activate
def test_connect_callback(api, client, x_app):
    q = parse_qs(urlparse(start(api)).query)
    state, challenge = q["state"][0], q["code_challenge"][0]
    tok = responses.post(TOKEN_URL, json={"access_token": "AT", "refresh_token": "RT", "expires_in": 7200,
                                          "scope": "tweet.read tweet.write users.read media.write offline.access"})
    responses.get("https://api.x.com/2/users/me",
                  json={"data": {"id": "99", "name": "Acme Coffee", "username": "acmecoffee"}})
    r = client.get("/oauth/x/callback", {"code": "C", "state": state})
    assert parse_qs(urlparse(r["Location"]).query) == {"x": ["connected"], "count": ["1"]}
    acc = SocialAccount.objects.get(platform=Platform.X)
    assert (acc.external_id, acc.display_name, acc.refresh_token) == ("99", "@acmecoffee", "RT")
    sent = parse_qs(tok.calls[0].request.body)
    verifier = sent["code_verifier"][0]
    assert base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode() == challenge
    # The verifier is single use.
    r = client.get("/oauth/x/callback", {"code": "C", "state": state})
    assert "reason=pkce_expired" in r["Location"]


def test_x_not_configured(api, settings):
    settings.X_CLIENT_ID = ""
    r = api().post("/api/v1/connect/x/", {"return_url": RETURN}, format="json")
    assert r.status_code == 503


@responses.activate
def test_revoke(tenant, xa):
    call = responses.post(lifecycle.X_REVOKE_URL, json={"revoked": True})
    assert lifecycle.revoke_remote(xa) == "revoked"
    sent = parse_qs(call.calls[0].request.body)
    assert sent["token"] == ["XR"] and sent["token_type_hint"] == ["refresh_token"]
