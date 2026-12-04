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
from apps.publishing.adapters.tiktok import API, MB, TikTokAdapter, chunk_plan, chunk_range

pytestmark = pytest.mark.django_db
UPLOAD = "https://open-upload.tiktokapis.com/video/?upload_id=U1&upload_token=T"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
RETURN = "http://localhost:3000/social"
OK = {"error": {"code": "ok", "message": "", "log_id": "L"}}


@pytest.fixture
def tt(tenant):
    return SocialAccount.objects.create(
        tenant=tenant, platform=Platform.TIKTOK, external_id="open-1", display_name="acme",
        access_token="TT-TOKEN", refresh_token="R1",
        token_expires_at=timezone.now() + timedelta(hours=2),
    )


@pytest.fixture
def clip(video):
    video.size_bytes = 25 * MB + 123
    video.save()
    return video


@pytest.fixture
def fake_storage():
    with mock.patch("apps.posts.storage.read_bytes",
                    side_effect=lambda key, first=None, last=None: b"x" * (last - first + 1)) as m:
        yield m


def target_for(tenant, account, asset, options=None):
    post = Post.objects.create(tenant=tenant, created_by="u1", format="reel", caption="hey")
    PostMedia.objects.create(post=post, asset=asset, position=0)
    return PostTarget.objects.create(post=post, account=account, options=options or {})


def ok(data):
    return {"data": data, **OK}


# ------------------------------------------------------------- chunking
@pytest.mark.parametrize("size,expected", [
    (3 * MB, (3 * MB, 1)),               # under 5 MB: single chunk
    (8 * MB, (8 * MB, 1)),               # under one 10 MB chunk
    (25 * MB + 123, (10 * MB, 2)),        # floor; last chunk absorbs the rest
    (100 * MB, (10 * MB, 10)),
])
def test_chunk_plan(size, expected):
    assert chunk_plan(size) == expected


def test_last_chunk_absorbs_remainder():
    size = 25 * MB + 123
    chunk, count = chunk_plan(size)
    assert chunk_range(0, chunk, count, size) == (0, 10 * MB - 1)
    assert chunk_range(1, chunk, count, size) == (10 * MB, size - 1)


# -------------------------------------------------------------- adapter
@responses.activate
def test_inbox_upload_then_inbox_status(tenant, tt, clip, fake_storage):
    init = responses.post(f"{API}/inbox/video/init/",
                          json=ok({"publish_id": "p1", "upload_url": UPLOAD}))
    responses.put(UPLOAD, status=206)
    responses.put(UPLOAD, status=201)
    status = responses.post(f"{API}/status/fetch/", json=ok({"status": "SEND_TO_USER_INBOX"}))

    r = TikTokAdapter(tt).publish(target_for(tenant, tt, clip))

    assert r.status == "inbox" and r.external_post_id == "p1"
    assert json.loads(init.calls[0].request.body) == {"source_info": {
        "source": "FILE_UPLOAD", "video_size": 25 * MB + 123,
        "chunk_size": 10 * MB, "total_chunk_count": 2}}
    assert init.calls[0].request.headers["Authorization"] == "Bearer TT-TOKEN"
    puts = [c.request for c in responses.calls if c.request.method == "PUT"]
    assert puts[0].headers["Content-Range"] == f"bytes 0-{10 * MB - 1}/{25 * MB + 123}"
    assert puts[1].headers["Content-Range"] == f"bytes {10 * MB}-{25 * MB + 122}/{25 * MB + 123}"
    assert puts[0].headers["Content-Type"] == "video/mp4"
    assert json.loads(status.calls[0].request.body) == {"publish_id": "p1"}


@responses.activate
def test_processing_then_inbox_without_reupload(tenant, tt, clip, fake_storage):
    responses.post(f"{API}/inbox/video/init/", json=ok({"publish_id": "p1", "upload_url": UPLOAD}))
    responses.put(UPLOAD, status=206)
    responses.put(UPLOAD, status=201)
    responses.post(f"{API}/status/fetch/", json=ok({"status": "PROCESSING_UPLOAD"}))
    t = target_for(tenant, tt, clip)

    r1 = TikTokAdapter(tt).publish(t)
    assert r1.status == "processing"

    responses.replace(responses.POST, f"{API}/status/fetch/",
                      json=ok({"status": "SEND_TO_USER_INBOX"}))
    assert TikTokAdapter(tt).publish(t).status == "inbox"
    assert fake_storage.call_count == 2  # not uploaded again


@responses.activate
def test_upload_resumes_from_failed_chunk(tenant, tt, clip, fake_storage):
    responses.post(f"{API}/inbox/video/init/", json=ok({"publish_id": "p1", "upload_url": UPLOAD}))
    responses.put(UPLOAD, status=206)
    responses.put(UPLOAD, status=502)
    t = target_for(tenant, tt, clip)
    with pytest.raises(RetryableError):
        TikTokAdapter(tt).publish(t)
    assert t.state["next_chunk"] == 1

    responses.replace(responses.PUT, UPLOAD, status=201)
    responses.post(f"{API}/status/fetch/", json=ok({"status": "SEND_TO_USER_INBOX"}))
    TikTokAdapter(tt).publish(t)
    assert fake_storage.call_args_list[-1].args[1] == 10 * MB  # only chunk 1 re-sent


@responses.activate
def test_expired_upload_url_starts_over(tenant, tt, clip, fake_storage):
    t = target_for(tenant, tt, clip)
    t.state = {"publish_id": "p1", "upload_url": UPLOAD, "chunk": 10 * MB, "count": 2,
               "next_chunk": 1}
    responses.put(UPLOAD, status=403)
    with pytest.raises(RetryableError):
        TikTokAdapter(tt).publish(t)
    assert "publish_id" not in t.state


@responses.activate
def test_failed_status_is_permanent(tenant, tt, clip):
    t = target_for(tenant, tt, clip)
    t.state = {"uploaded": True, "publish_id": "p1"}
    responses.post(f"{API}/status/fetch/",
                   json=ok({"status": "FAILED", "fail_reason": "file_format_check_failed"}))
    with pytest.raises(PermanentError, match="file_format_check_failed"):
        TikTokAdapter(tt).publish(t)


@responses.activate
def test_error_codes(tenant, tt, clip):
    responses.post(f"{API}/inbox/video/init/", status=401,
                   json={"data": {}, "error": {"code": "access_token_invalid", "message": "x"}})
    with pytest.raises(AuthError):
        TikTokAdapter(tt).publish(target_for(tenant, tt, clip))
    responses.replace(responses.POST, f"{API}/inbox/video/init/", status=429,
                      json={"data": {}, "error": {"code": "rate_limit_exceeded", "message": "x"}})
    with pytest.raises(RetryableError):
        TikTokAdapter(tt).publish(target_for(tenant, tt, clip))


@responses.activate
def test_direct_post_checks_privacy(tenant, tt, clip, fake_storage, settings):
    settings.TIKTOK_DIRECT_POST = True
    responses.post(f"{API}/creator_info/query/",
                   json=ok({"privacy_level_options": ["SELF_ONLY"]}))
    init = responses.post(f"{API}/video/init/", json=ok({"publish_id": "p2", "upload_url": UPLOAD}))
    responses.put(UPLOAD, status=206)
    responses.put(UPLOAD, status=201)
    responses.post(f"{API}/status/fetch/", json=ok({
        "status": "PUBLISH_COMPLETE", "publicaly_available_post_id": [7300000000000000001]}))

    r = TikTokAdapter(tt).publish(target_for(tenant, tt, clip, options={"privacy_level": "SELF_ONLY"}))

    assert r.status == "published" and r.external_post_id == "7300000000000000001"
    info = json.loads(init.calls[0].request.body)["post_info"]
    assert info["privacy_level"] == "SELF_ONLY" and info["title"] == "hey"
    # nothing was turned on by the user: interactions off, no commercial content
    assert info["disable_comment"] and info["disable_duet"] and info["disable_stitch"]
    assert info["brand_organic_toggle"] is False and info["brand_content_toggle"] is False


@responses.activate
def test_direct_post_rejects_disallowed_privacy(tenant, tt, clip, settings):
    settings.TIKTOK_DIRECT_POST = True
    responses.post(f"{API}/creator_info/query/",
                   json=ok({"privacy_level_options": ["SELF_ONLY"]}))
    t = target_for(tenant, tt, clip, options={"privacy_level": "PUBLIC_TO_EVERYONE"})
    with pytest.raises(PermanentError, match="isn't available"):
        TikTokAdapter(tt).publish(t)


@responses.activate
def test_refresh_rotates_refresh_token(tenant, tt, clip, fake_storage):
    tt.token_expires_at = timezone.now() - timedelta(minutes=1)
    tt.save()
    refresh = responses.post(TOKEN_URL, json={"access_token": "NEW", "expires_in": 7200,
                                              "refresh_token": "R2", "scope": "video.upload"})
    init = responses.post(f"{API}/inbox/video/init/",
                          json=ok({"publish_id": "p1", "upload_url": UPLOAD}))
    responses.put(UPLOAD, status=206)
    responses.put(UPLOAD, status=201)
    responses.post(f"{API}/status/fetch/", json=ok({"status": "SEND_TO_USER_INBOX"}))

    TikTokAdapter(tt).publish(target_for(tenant, tt, clip))

    sent = parse_qs(refresh.calls[0].request.body)
    assert sent["grant_type"] == ["refresh_token"] and sent["refresh_token"] == ["R1"]
    assert init.calls[0].request.headers["Authorization"] == "Bearer NEW"
    tt.refresh_from_db()
    assert tt.refresh_token == "R2" and tt.access_token == "NEW"


def test_images_need_photos_enabled(tenant, tt, image, settings):
    settings.TIKTOK_PHOTOS = False
    post = Post.objects.create(tenant=tenant, created_by="u1", format="feed", caption="x")
    PostMedia.objects.create(post=post, asset=image, position=0)
    t = PostTarget.objects.create(post=post, account=tt)
    with pytest.raises(PermanentError, match="verified"):
        TikTokAdapter(tt).validate(t)


def test_reel_with_image_rejected(tenant, tt, image, settings):
    settings.TIKTOK_PHOTOS = True
    with pytest.raises(PermanentError, match="reel needs a video"):
        TikTokAdapter(tt).validate(target_for(tenant, tt, image))


def photo_target(tenant, tt, images, caption="Winter menu\nAll week"):
    post = Post.objects.create(tenant=tenant, created_by="u1", format="carousel", caption=caption)
    for i, a in enumerate(images):
        PostMedia.objects.create(post=post, asset=a, position=i)
    return PostTarget.objects.create(post=post, account=tt)


@responses.activate
def test_photo_post_inbox(tenant, tt, image, settings):
    settings.TIKTOK_PHOTOS = True
    settings.TIKTOK_DIRECT_POST = False
    init = responses.post(f"{API}/content/init/", json=ok({"publish_id": "ph1"}))
    responses.post(f"{API}/status/fetch/", json=ok({"status": "SEND_TO_USER_INBOX"}))
    r = TikTokAdapter(tt).publish(photo_target(tenant, tt, [image, image]))
    assert r.status == "inbox" and r.external_post_id == "ph1"
    b = json.loads(init.calls[0].request.body)
    assert b["media_type"] == "PHOTO" and b["post_mode"] == "MEDIA_UPLOAD"
    assert b["source_info"] == {"source": "PULL_FROM_URL", "photo_cover_index": 0,
                                "photo_images": [image.public_url, image.public_url]}
    assert b["post_info"] == {"title": "Winter menu", "description": "Winter menu\nAll week"}


@responses.activate
def test_photo_post_direct(tenant, tt, image, settings):
    settings.TIKTOK_PHOTOS = True
    settings.TIKTOK_DIRECT_POST = True
    responses.post(f"{API}/creator_info/query/",
                   json=ok({"privacy_level_options": ["SELF_ONLY", "PUBLIC_TO_EVERYONE"]}))
    init = responses.post(f"{API}/content/init/", json=ok({"publish_id": "ph2"}))
    responses.post(f"{API}/status/fetch/", json=ok({"status": "PUBLISH_COMPLETE"}))
    t = photo_target(tenant, tt, [image])
    t.options = {"privacy_level": "PUBLIC_TO_EVERYONE"}
    r = TikTokAdapter(tt).publish(t)
    assert r.status == "published"
    b = json.loads(init.calls[0].request.body)
    assert b["post_mode"] == "DIRECT_POST" and b["post_info"]["privacy_level"] == "PUBLIC_TO_EVERYONE"


@responses.activate
def test_unverified_domain_is_permanent(tenant, tt, image, settings):
    settings.TIKTOK_PHOTOS = True
    settings.TIKTOK_DIRECT_POST = False
    responses.post(f"{API}/content/init/", status=403, json={
        "data": {}, "error": {"code": "url_ownership_unverified", "message": "verify"}})
    with pytest.raises(PermanentError, match="url_ownership_unverified"):
        TikTokAdapter(tt).publish(photo_target(tenant, tt, [image]))


def test_task_marks_inbox_status(tenant, tt, clip):
    t = target_for(tenant, tt, clip)
    PostTarget.objects.filter(id=t.id).update(status=PostTarget.Status.QUEUED)
    adapter = mock.Mock()
    adapter.publish.return_value = PublishResult(status="inbox", external_post_id="p1")
    with mock.patch.object(tasks, "get_adapter", return_value=adapter):
        assert tasks.publish_target(t.id) == "inbox"
    t.refresh_from_db()
    assert t.status == PostTarget.Status.IN_INBOX and t.external_post_id == "p1"


# ------------------------------------------------------------------ oauth
@pytest.fixture
def tiktok_app(settings):
    settings.TIKTOK_CLIENT_KEY = "CK"
    settings.TIKTOK_CLIENT_SECRET = "CS"
    settings.TIKTOK_DIRECT_POST = False
    settings.ORQELO_RETURN_URL_HOSTS = ["localhost"]


def start(api):
    r = api().post("/api/v1/connect/tiktok/", {"return_url": RETURN}, format="json")
    assert r.status_code == 200, r.content
    return r.json()["authorize_url"]


def test_connect_start(api, tiktok_app):
    url = urlparse(start(api))
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert url.netloc == "www.tiktok.com" and url.path == "/v2/auth/authorize/"
    assert q["client_key"] == "CK" and q["scope"] == "user.info.basic,video.upload"


@responses.activate
def test_connect_callback(api, client, tiktok_app):
    state = parse_qs(urlparse(start(api)).query)["state"][0]
    tok = responses.post(TOKEN_URL, json={
        "access_token": "AT", "expires_in": 7200, "open_id": "open-9", "refresh_token": "RT",
        "refresh_expires_in": 15552000, "scope": "user.info.basic,video.upload"})
    responses.get("https://open.tiktokapis.com/v2/user/info/",
                  json={"data": {"user": {"open_id": "open-9", "display_name": "Chehab"}}, **OK})

    r = client.get("/oauth/tiktok/callback", {"code": "C", "state": state})

    assert parse_qs(urlparse(r["Location"]).query) == {"tiktok": ["connected"], "count": ["1"]}
    acc = SocialAccount.objects.get(platform=Platform.TIKTOK)
    assert (acc.external_id, acc.display_name, acc.refresh_token) == ("open-9", "Chehab", "RT")
    assert acc.scopes == ["user.info.basic", "video.upload"]
    sent = parse_qs(tok.calls[0].request.body)
    assert sent["client_key"] == ["CK"] and sent["grant_type"] == ["authorization_code"]


@responses.activate
def test_connect_token_error(api, client, tiktok_app):
    state = parse_qs(urlparse(start(api)).query)["state"][0]
    responses.post(TOKEN_URL, json={"error": "invalid_grant", "error_description": "x"})
    r = client.get("/oauth/tiktok/callback", {"code": "C", "state": state})
    assert "tiktok=error" in r["Location"] and not SocialAccount.objects.exists()


# ------------------------------------------------- direct-post UX rules
def test_direct_post_needs_a_privacy_choice(tenant, tt, clip, settings):
    settings.TIKTOK_DIRECT_POST = True
    with pytest.raises(PermanentError, match="Choose who can view"):
        TikTokAdapter(tt).validate(target_for(tenant, tt, clip))


@pytest.mark.parametrize("opts,msg", [
    ({"privacy_level": "PUBLIC_TO_EVERYONE", "commercial": True}, "promotes yourself"),
    ({"privacy_level": "SELF_ONLY", "commercial": True, "brand_content": True}, "cannot be set to private"),
])
def test_commercial_disclosure_rules(tenant, tt, clip, settings, opts, msg):
    settings.TIKTOK_DIRECT_POST = True
    with pytest.raises(PermanentError, match=msg):
        TikTokAdapter(tt).validate(target_for(tenant, tt, clip, options=opts))


def test_direct_post_rules_ignored_in_inbox_mode(tenant, tt, clip, settings):
    settings.TIKTOK_DIRECT_POST = False
    TikTokAdapter(tt).validate(target_for(tenant, tt, clip))  # no privacy needed


def _direct(settings, info):
    settings.TIKTOK_DIRECT_POST = True
    responses.post(f"{API}/creator_info/query/", json=ok(info))
    init = responses.post(f"{API}/video/init/", json=ok({"publish_id": "p2", "upload_url": UPLOAD}))
    responses.put(UPLOAD, status=201)
    responses.post(f"{API}/status/fetch/", json=ok({"status": "PUBLISH_COMPLETE"}))
    return init


@responses.activate
def test_user_choices_sent_and_creator_settings_win(tenant, tt, clip, fake_storage, settings):
    init = _direct(settings, {"privacy_level_options": ["PUBLIC_TO_EVERYONE"], "duet_disabled": True})
    opts = {"privacy_level": "PUBLIC_TO_EVERYONE", "allow_comment": True, "allow_duet": True,
            "allow_stitch": False, "commercial": True, "brand_organic": True, "brand_content": True}
    TikTokAdapter(tt).publish(target_for(tenant, tt, clip, options=opts))
    info = json.loads(init.calls[0].request.body)["post_info"]
    assert info["disable_comment"] is False
    assert info["disable_duet"] is True      # creator turned Duets off in TikTok
    assert info["disable_stitch"] is True    # user didn't turn it on
    assert info["brand_organic_toggle"] is True and info["brand_content_toggle"] is True


@responses.activate
def test_legacy_disable_flags_still_honoured(tenant, tt, clip, fake_storage, settings):
    init = _direct(settings, {"privacy_level_options": ["SELF_ONLY"]})
    opts = {"privacy_level": "SELF_ONLY", "disable_comment": False}
    TikTokAdapter(tt).publish(target_for(tenant, tt, clip, options=opts))
    assert json.loads(init.calls[0].request.body)["post_info"]["disable_comment"] is False


@responses.activate
def test_video_longer_than_creator_limit(tenant, tt, clip, settings):
    settings.TIKTOK_DIRECT_POST = True
    clip.duration_seconds = 700
    clip.save()
    responses.post(f"{API}/creator_info/query/",
                   json=ok({"privacy_level_options": ["SELF_ONLY"], "max_video_post_duration_sec": 600}))
    with pytest.raises(PermanentError, match="up to 600 seconds"):
        TikTokAdapter(tt).publish(target_for(tenant, tt, clip, options={"privacy_level": "SELF_ONLY"}))


@responses.activate
@pytest.mark.parametrize("code,wait", [("spam_risk_too_many_posts", 6 * 3600),
                                       ("reached_active_user_cap", 3600)])
def test_cannot_post_now_defers(tenant, tt, clip, settings, code, wait):
    from apps.publishing.adapters import DeferError
    settings.TIKTOK_DIRECT_POST = True
    responses.post(f"{API}/creator_info/query/", json={"data": {}, "error": {"code": code, "message": "x"}})
    with pytest.raises(DeferError) as e:
        TikTokAdapter(tt).publish(target_for(tenant, tt, clip, options={"privacy_level": "SELF_ONLY"}))
    assert e.value.retry_in == wait


@responses.activate
def test_creator_info_endpoint(api, tt, settings):
    settings.TIKTOK_DIRECT_POST = False
    assert api().get(f"/api/v1/accounts/{tt.id}/tiktok-creator/").status_code == 409
    settings.TIKTOK_DIRECT_POST = True
    responses.post(f"{API}/creator_info/query/", json=ok({
        "creator_nickname": "Acme", "creator_username": "acme", "creator_avatar_url": "https://x/a.jpg",
        "privacy_level_options": ["SELF_ONLY", "PUBLIC_TO_EVERYONE"], "comment_disabled": False,
        "duet_disabled": True, "stitch_disabled": False, "max_video_post_duration_sec": 600,
        "something_else": 1}))
    body = api().get(f"/api/v1/accounts/{tt.id}/tiktok-creator/").json()
    assert body["creator_nickname"] == "Acme" and body["duet_disabled"] is True
    assert "something_else" not in body


def test_config_endpoint(api, settings):
    settings.TIKTOK_DIRECT_POST = True
    body = api().get("/api/v1/config/").json()
    assert body["tiktok_direct_post"] is True and "ai_captions" in body


@responses.activate
def test_ai_label_video_and_photo(tenant, tt, clip, image, fake_storage, settings):
    init = _direct(settings, {"privacy_level_options": ["SELF_ONLY"]})
    TikTokAdapter(tt).publish(target_for(tenant, tt, clip, options={"privacy_level": "SELF_ONLY", "ai_generated": True}))
    assert json.loads(init.calls[0].request.body)["post_info"]["is_aigc"] is True

    settings.TIKTOK_PHOTOS = True
    photo_init = responses.post(f"{API}/content/init/", json=ok({"publish_id": "ph"}))
    t = photo_target(tenant, tt, [image])
    t.options = {"privacy_level": "SELF_ONLY", "ai_generated": True}
    TikTokAdapter(tt).publish(t)
    body = json.loads(photo_init.calls[0].request.body)
    assert body["is_aigc"] is True and "is_aigc" not in body["post_info"]
