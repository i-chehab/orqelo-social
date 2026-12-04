import json
from datetime import timedelta
from unittest import mock
from urllib.parse import parse_qs, urlparse

import pytest
import responses
from django.utils import timezone

from apps.accounts.models import Platform, SocialAccount
from apps.posts.models import Post, PostMedia, PostTarget
from apps.publishing import tasks
from apps.publishing.adapters import AuthError, PermanentError, PublishResult, RetryableError
from apps.publishing.adapters.youtube import CHUNK, UPLOAD_URL, YouTubeAdapter

pytestmark = pytest.mark.django_db
SESSION = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=S1"
TOKEN_URL = "https://oauth2.googleapis.com/token"
TOTAL = CHUNK + 100
RETURN = "http://localhost:3000/social"


@pytest.fixture
def yt(tenant):
    return SocialAccount.objects.create(
        tenant=tenant, platform=Platform.YOUTUBE, external_id="UC123", display_name="Acme TV",
        access_token="YT-TOKEN", refresh_token="RT",
        token_expires_at=timezone.now() + timedelta(hours=1),
    )


@pytest.fixture
def clip(video):
    video.size_bytes = TOTAL
    video.save()
    return video


@pytest.fixture
def fake_storage():
    with mock.patch("apps.posts.storage.read_bytes",
                    side_effect=lambda key, first=None, last=None: b"x" * (last - first + 1)) as m:
        yield m


def target_for(tenant, account, asset, fmt="reel", caption="My short\nmore text", options=None):
    post = Post.objects.create(tenant=tenant, created_by="u1", format=fmt, caption=caption)
    PostMedia.objects.create(post=post, asset=asset, position=0)
    return PostTarget.objects.create(post=post, account=account, options=options or {})


def start_session():
    return responses.post(UPLOAD_URL, status=200, headers={"Location": SESSION})


@responses.activate
def test_chunked_upload(tenant, yt, clip, fake_storage):
    start = start_session()
    responses.put(SESSION, status=308, headers={"Range": f"bytes=0-{CHUNK - 1}"})
    responses.put(SESSION, status=201, json={"id": "VID1"})

    r = YouTubeAdapter(yt).publish(target_for(tenant, yt, clip))

    assert r.status == "published" and r.external_post_id == "VID1"
    assert r.external_url == "https://www.youtube.com/watch?v=VID1"
    req = start.calls[0].request
    assert req.headers["X-Upload-Content-Length"] == str(TOTAL)
    assert req.headers["Authorization"] == "Bearer YT-TOKEN"
    meta = json.loads(req.body)
    assert meta["snippet"]["title"] == "My short"
    assert meta["snippet"]["description"] == "My short\nmore text"
    assert meta["status"] == {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
                              "containsSyntheticMedia": False}
    puts = [c for c in responses.calls if c.request.method == "PUT"]
    assert puts[0].request.headers["Content-Range"] == f"bytes 0-{CHUNK - 1}/{TOTAL}"
    assert puts[1].request.headers["Content-Range"] == f"bytes {CHUNK}-{TOTAL - 1}/{TOTAL}"


@responses.activate
def test_resume_asks_server_then_sends_rest(tenant, yt, clip, fake_storage):
    t = target_for(tenant, yt, clip)
    t.state = {"session_uri": SESSION, "offset": 0}
    q = responses.put(SESSION, status=308, headers={"Range": f"bytes=0-{CHUNK - 1}"})
    responses.put(SESSION, status=201, json={"id": "VID2"})

    r = YouTubeAdapter(yt).publish(t)

    assert r.external_post_id == "VID2"
    assert q.calls[0].request.headers["Content-Range"] == f"bytes */{TOTAL}"
    fake_storage.assert_called_once_with(clip.storage_key, CHUNK, TOTAL - 1)


@responses.activate
def test_resume_when_already_complete(tenant, yt, clip, fake_storage):
    t = target_for(tenant, yt, clip)
    t.state = {"session_uri": SESSION, "offset": TOTAL}
    responses.put(SESSION, status=200, json={"id": "VID3"})
    assert YouTubeAdapter(yt).publish(t).external_post_id == "VID3"
    fake_storage.assert_not_called()


@responses.activate
def test_server_error_keeps_session(tenant, yt, clip, fake_storage):
    start_session()
    responses.put(SESSION, status=503)
    t = target_for(tenant, yt, clip)
    with pytest.raises(RetryableError):
        YouTubeAdapter(yt).publish(t)
    assert t.state["session_uri"] == SESSION


@responses.activate
def test_expired_session_starts_over(tenant, yt, clip, fake_storage):
    t = target_for(tenant, yt, clip)
    t.state = {"session_uri": SESSION, "offset": 100}
    responses.put(SESSION, status=404)
    with pytest.raises(RetryableError, match="expired"):
        YouTubeAdapter(yt).publish(t)
    assert "session_uri" not in t.state


@responses.activate
def test_quota_exceeded_is_retryable(tenant, yt, clip):
    responses.post(UPLOAD_URL, status=403, json={"error": {
        "message": "quota", "errors": [{"reason": "quotaExceeded"}]}})
    with pytest.raises(RetryableError):
        YouTubeAdapter(yt).publish(target_for(tenant, yt, clip))


@responses.activate
def test_forbidden_is_permanent(tenant, yt, clip):
    responses.post(UPLOAD_URL, status=403, json={"error": {
        "message": "no channel", "errors": [{"reason": "youtubeSignupRequired"}]}})
    with pytest.raises(PermanentError):
        YouTubeAdapter(yt).publish(target_for(tenant, yt, clip))


@responses.activate
def test_refreshes_token_before_upload(tenant, yt, clip, fake_storage):
    yt.token_expires_at = timezone.now() + timedelta(minutes=1)
    yt.save()
    refresh = responses.post(TOKEN_URL, json={"access_token": "NEW", "expires_in": 3599})
    start = start_session()
    responses.put(SESSION, status=308, headers={"Range": f"bytes=0-{CHUNK - 1}"})
    responses.put(SESSION, status=201, json={"id": "V"})

    YouTubeAdapter(yt).publish(target_for(tenant, yt, clip))

    assert parse_qs(refresh.calls[0].request.body)["grant_type"] == ["refresh_token"]
    assert start.calls[0].request.headers["Authorization"] == "Bearer NEW"
    yt.refresh_from_db()
    assert yt.access_token == "NEW" and yt.refresh_token == "RT"
    assert yt.token_expires_at > timezone.now() + timedelta(minutes=50)


@responses.activate
def test_revoked_refresh_token_is_auth_error(tenant, yt, clip):
    yt.token_expires_at = timezone.now() - timedelta(minutes=1)
    yt.save()
    responses.post(TOKEN_URL, status=400, json={"error": "invalid_grant"})
    with pytest.raises(AuthError):
        YouTubeAdapter(yt).publish(target_for(tenant, yt, clip))


def test_requires_one_video(tenant, yt, image):
    with pytest.raises(PermanentError, match="one video"):
        YouTubeAdapter(yt).validate(target_for(tenant, yt, image))


def test_options_title_privacy(tenant, yt, clip):
    t = target_for(tenant, yt, clip, options={"title": "T" * 150, "privacy": "unlisted"})
    meta = YouTubeAdapter(yt)._metadata(t)
    assert len(meta["snippet"]["title"]) == 100 and meta["status"]["privacyStatus"] == "unlisted"


def test_task_lets_adapter_refresh_expired_token(tenant, yt, clip):
    SocialAccount.objects.filter(id=yt.id).update(token_expires_at=timezone.now() - timedelta(1))
    t = target_for(tenant, yt, clip)
    PostTarget.objects.filter(id=t.id).update(status=PostTarget.Status.QUEUED)
    adapter = mock.Mock()
    adapter.publish.return_value = PublishResult(status="published", external_post_id="V")
    with mock.patch.object(tasks, "get_adapter", return_value=adapter):
        assert tasks.publish_target(t.id) == "published"


# ------------------------------------------------------------------ oauth
@pytest.fixture
def google_app(settings):
    settings.GOOGLE_CLIENT_ID = "GID"
    settings.GOOGLE_CLIENT_SECRET = "GSECRET"
    settings.ORQELO_RETURN_URL_HOSTS = ["localhost"]


def start(api):
    r = api().post("/api/v1/connect/youtube/", {"return_url": RETURN}, format="json")
    assert r.status_code == 200, r.content
    return r.json()["authorize_url"]


def test_connect_start(api, google_app):
    q = {k: v[0] for k, v in parse_qs(urlparse(start(api)).query).items()}
    assert q["access_type"] == "offline" and q["prompt"] == "consent"
    assert "youtube.upload" in q["scope"] and q["client_id"] == "GID"


@responses.activate
def test_connect_callback_saves_channel(api, client, google_app):
    state = parse_qs(urlparse(start(api)).query)["state"][0]
    responses.post(TOKEN_URL, json={"access_token": "AT", "refresh_token": "R1",
                                    "expires_in": 3599, "scope": "a b"})
    ch = responses.get("https://www.googleapis.com/youtube/v3/channels",
                       json={"items": [{"id": "UC9", "snippet": {"title": "Chehab"}}]})

    r = client.get("/oauth/youtube/callback", {"code": "C", "state": state})

    assert parse_qs(urlparse(r["Location"]).query) == {"youtube": ["connected"], "count": ["1"]}
    acc = SocialAccount.objects.get(platform=Platform.YOUTUBE)
    assert (acc.external_id, acc.display_name, acc.refresh_token) == ("UC9", "Chehab", "R1")
    assert ch.calls[0].request.headers["Authorization"] == "Bearer AT"


@responses.activate
def test_reconnect_keeps_refresh_token_if_omitted(api, client, google_app, tenant):
    SocialAccount.objects.create(tenant=tenant, platform=Platform.YOUTUBE, external_id="UC9",
                                 access_token="OLD", refresh_token="KEEP")
    state = parse_qs(urlparse(start(api)).query)["state"][0]
    responses.post(TOKEN_URL, json={"access_token": "AT2", "expires_in": 3599})
    responses.get("https://www.googleapis.com/youtube/v3/channels",
                  json={"items": [{"id": "UC9", "snippet": {"title": "Chehab"}}]})
    client.get("/oauth/youtube/callback", {"code": "C", "state": state})
    acc = SocialAccount.objects.get(platform=Platform.YOUTUBE)
    assert acc.access_token == "AT2" and acc.refresh_token == "KEEP"


@responses.activate
def test_connect_no_channel(api, client, google_app):
    state = parse_qs(urlparse(start(api)).query)["state"][0]
    responses.post(TOKEN_URL, json={"access_token": "AT", "expires_in": 3599})
    responses.get("https://www.googleapis.com/youtube/v3/channels", json={"items": []})
    r = client.get("/oauth/youtube/callback", {"code": "C", "state": state})
    assert "reason=no_channel" in r["Location"]


def test_ai_label(tenant, yt, clip):
    t = target_for(tenant, yt, clip, options={"ai_generated": True})
    assert YouTubeAdapter(yt)._metadata(t)["status"]["containsSyntheticMedia"] is True
