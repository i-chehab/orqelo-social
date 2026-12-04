import json
from datetime import timedelta
from unittest import mock
from urllib.parse import parse_qs, urlparse

import pytest
import responses
from django.utils import timezone

from apps.accounts.models import Platform, SocialAccount
from apps.posts.models import MediaAsset, Post, PostMedia, PostTarget
from apps.publishing import tasks
from apps.publishing.adapters import AuthError, PermanentError, RetryableError
from apps.publishing.adapters.linkedin import API, LinkedInAdapter

pytestmark = pytest.mark.django_db
AUTHOR = "urn:li:person:abc"
RETURN = "http://localhost:3000/social"


def target_for(tenant, account, fmt, assets, caption="hello"):
    post = Post.objects.create(tenant=tenant, created_by="u1", format=fmt, caption=caption)
    for i, a in enumerate(assets):
        PostMedia.objects.create(post=post, asset=a, position=i)
    return PostTarget.objects.create(post=post, account=account)


def body(call):
    return json.loads(call.request.body)


@pytest.fixture
def fake_storage():
    with mock.patch("apps.posts.storage.read_bytes",
                    side_effect=lambda key, first=None, last=None: f"{key}:{first}-{last}".encode()
                    ) as m:
        yield m


# ---------------------------------------------------------------- adapter
@responses.activate
def test_text_post(tenant, li_account):
    posts = responses.post(f"{API}/posts", status=201,
                           headers={"x-restli-id": "urn:li:share:1"})
    r = LinkedInAdapter(li_account).publish(target_for(tenant, li_account, "feed", []))
    assert r.status == "published" and r.external_post_id == "urn:li:share:1"
    b = body(posts.calls[0])
    assert b["author"] == AUTHOR and b["commentary"] == "hello" and "content" not in b
    h = posts.calls[0].request.headers
    assert h["Authorization"] == "Bearer LI-TOKEN"
    assert h["X-Restli-Protocol-Version"] == "2.0.0" and h["Linkedin-Version"]


@responses.activate
def test_image_post(tenant, li_account, image, fake_storage):
    init = responses.post(f"{API}/images?action=initializeUpload", json={"value": {
        "uploadUrl": "https://www.linkedin.com/dms-uploads/img1", "image": "urn:li:image:1"}})
    put = responses.put("https://www.linkedin.com/dms-uploads/img1", status=201)
    posts = responses.post(f"{API}/posts", status=201, headers={"x-restli-id": "urn:li:share:2"})

    LinkedInAdapter(li_account).publish(target_for(tenant, li_account, "feed", [image]))

    assert body(init.calls[0]) == {"initializeUploadRequest": {"owner": AUTHOR}}
    assert put.calls[0].request.body == b"t1/a.jpg:None-None"
    assert body(posts.calls[0])["content"] == {"media": {"id": "urn:li:image:1"}}


@responses.activate
def test_multi_image(tenant, li_account, image, fake_storage):
    second = MediaAsset.objects.create(tenant=tenant, kind="image", storage_key="t1/b.jpg",
                                       public_url="https://cdn/b.jpg", mime_type="image/jpeg")
    responses.post(f"{API}/images?action=initializeUpload", json={"value": {
        "uploadUrl": "https://www.linkedin.com/dms-uploads/i1", "image": "urn:li:image:1"}})
    responses.post(f"{API}/images?action=initializeUpload", json={"value": {
        "uploadUrl": "https://www.linkedin.com/dms-uploads/i2", "image": "urn:li:image:2"}})
    responses.put("https://www.linkedin.com/dms-uploads/i1")
    responses.put("https://www.linkedin.com/dms-uploads/i2")
    posts = responses.post(f"{API}/posts", status=201, headers={"x-restli-id": "urn:li:share:3"})

    LinkedInAdapter(li_account).publish(target_for(tenant, li_account, "carousel", [image, second]))
    images = body(posts.calls[0])["content"]["multiImage"]["images"]
    assert [i["id"] for i in images] == ["urn:li:image:1", "urn:li:image:2"]


@responses.activate
def test_video_chunked_upload(tenant, li_account, video, fake_storage):
    video.size_bytes = 6_000_000
    video.save()
    parts = [
        {"uploadUrl": "https://www.linkedin.com/dms-uploads/v/p0", "firstByte": 0, "lastByte": 4194303},
        {"uploadUrl": "https://www.linkedin.com/dms-uploads/v/p1", "firstByte": 4194304, "lastByte": 5999999},
    ]
    init = responses.post(f"{API}/videos?action=initializeUpload", json={"value": {
        "video": "urn:li:video:V", "uploadToken": "", "uploadInstructions": parts}})
    p0 = responses.put(parts[0]["uploadUrl"], headers={"etag": "E0"})
    p1 = responses.put(parts[1]["uploadUrl"], headers={"etag": "E1"})
    fin = responses.post(f"{API}/videos?action=finalizeUpload")
    posts = responses.post(f"{API}/posts", status=201, headers={"x-restli-id": "urn:li:share:4"})

    r = LinkedInAdapter(li_account).publish(target_for(tenant, li_account, "feed", [video]))

    assert body(init.calls[0])["initializeUploadRequest"]["fileSizeBytes"] == 6_000_000
    assert p0.calls[0].request.body == b"t1/v.mp4:0-4194303"
    assert p1.calls[0].request.body == b"t1/v.mp4:4194304-5999999"
    assert body(fin.calls[0])["finalizeUploadRequest"] == {
        "video": "urn:li:video:V", "uploadToken": "", "uploadedPartIds": ["E0", "E1"]}
    assert body(posts.calls[0])["content"] == {"media": {"id": "urn:li:video:V"}}
    assert r.status == "published"


@responses.activate
def test_video_resumes_after_failed_part(tenant, li_account, video, fake_storage):
    video.size_bytes = 6_000_000
    video.save()
    parts = [
        {"uploadUrl": "https://www.linkedin.com/dms-uploads/v/p0", "firstByte": 0, "lastByte": 4194303},
        {"uploadUrl": "https://www.linkedin.com/dms-uploads/v/p1", "firstByte": 4194304, "lastByte": 5999999},
    ]
    responses.post(f"{API}/videos?action=initializeUpload", json={"value": {
        "video": "urn:li:video:V", "uploadToken": "", "uploadInstructions": parts}})
    p0 = responses.put(parts[0]["uploadUrl"], headers={"etag": "E0"})
    responses.put(parts[1]["uploadUrl"], status=503)
    t = target_for(tenant, li_account, "feed", [video])
    with pytest.raises(RetryableError):
        LinkedInAdapter(li_account).publish(t)
    assert t.state["etags"] == ["E0"]

    responses.replace(responses.PUT, parts[1]["uploadUrl"], headers={"etag": "E1"})
    responses.post(f"{API}/videos?action=finalizeUpload")
    responses.post(f"{API}/posts", status=201, headers={"x-restli-id": "urn:li:share:5"})
    assert LinkedInAdapter(li_account).publish(t).status == "published"
    assert p0.call_count == 1  # first part not re-sent


@responses.activate
def test_media_not_ready_returns_processing(tenant, li_account, image, fake_storage):
    t = target_for(tenant, li_account, "feed", [image])
    t.state = {"image_urns": ["urn:li:image:1"]}
    responses.post(f"{API}/posts", status=400,
                   json={"message": "MEDIA_ASSET_WAITING_UPLOAD", "status": 400})
    r = LinkedInAdapter(li_account).publish(t)
    assert r.status == "processing" and r.retry_in == 30


@responses.activate
def test_401_is_auth_error(tenant, li_account):
    responses.post(f"{API}/posts", status=401, json={"message": "Invalid access token"})
    with pytest.raises(AuthError):
        LinkedInAdapter(li_account).publish(target_for(tenant, li_account, "feed", []))


@responses.activate
def test_429_is_retryable(tenant, li_account):
    responses.post(f"{API}/posts", status=429)
    with pytest.raises(RetryableError):
        LinkedInAdapter(li_account).publish(target_for(tenant, li_account, "feed", []))


@pytest.mark.parametrize("fmt", ["story", "reel"])
def test_rejects_story_and_reel(tenant, li_account, video, fmt):
    with pytest.raises(PermanentError, match="no stories or reels"):
        LinkedInAdapter(li_account).validate(target_for(tenant, li_account, fmt, [video]))


def test_multi_image_rejects_video(tenant, li_account, image, video):
    with pytest.raises(PermanentError, match="images only"):
        LinkedInAdapter(li_account).validate(
            target_for(tenant, li_account, "carousel", [image, video]))


def test_expired_token_fails_before_calling_linkedin(tenant, li_account):
    li_account.token_expires_at = timezone.now() - timedelta(minutes=1)
    li_account.save()
    t = target_for(tenant, li_account, "feed", [])
    PostTarget.objects.filter(id=t.id).update(status=PostTarget.Status.QUEUED)
    with mock.patch.object(tasks, "get_adapter") as get:
        assert tasks.publish_target(t.id) == "failed"
    get.assert_not_called()
    li_account.refresh_from_db()
    assert li_account.status == SocialAccount.Status.NEEDS_REAUTH


# ------------------------------------------------------------------ oauth
@pytest.fixture
def linkedin_app(settings):
    settings.LINKEDIN_CLIENT_ID = "LICLIENT"
    settings.LINKEDIN_CLIENT_SECRET = "LISECRET"
    settings.ORQELO_RETURN_URL_HOSTS = ["localhost"]


def start(api):
    r = api().post("/api/v1/connect/linkedin/", {"return_url": RETURN}, format="json")
    assert r.status_code == 200, r.content
    return r.json()["authorize_url"]


def test_connect_start(api, linkedin_app):
    url = urlparse(start(api))
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert url.netloc == "www.linkedin.com" and url.path == "/oauth/v2/authorization"
    assert q["client_id"] == "LICLIENT" and q["scope"] == "openid profile w_member_social"


@responses.activate
def test_connect_callback(api, client, linkedin_app):
    state = parse_qs(urlparse(start(api)).query)["state"][0]
    token = responses.post("https://www.linkedin.com/oauth/v2/accessToken",
                           json={"access_token": "AT", "expires_in": 5184000,
                                 "scope": "openid,profile,w_member_social"})
    responses.get("https://api.linkedin.com/v2/userinfo", json={"sub": "abc", "name": "Ibrahim"})

    r = client.get("/oauth/linkedin/callback", {"code": "CODE", "state": state})

    assert parse_qs(urlparse(r["Location"]).query) == {"linkedin": ["connected"], "count": ["1"]}
    acc = SocialAccount.objects.get(platform=Platform.LINKEDIN)
    assert acc.external_id == AUTHOR and acc.access_token == "AT" and acc.display_name == "Ibrahim"
    assert acc.token_expires_at > timezone.now() + timedelta(days=59)
    assert acc.scopes == ["openid", "profile", "w_member_social"]
    sent = parse_qs(token.calls[0].request.body)
    assert sent["grant_type"] == ["authorization_code"] and sent["client_secret"] == ["LISECRET"]


@responses.activate
def test_connect_callback_token_failure(api, client, linkedin_app):
    state = parse_qs(urlparse(start(api)).query)["state"][0]
    responses.post("https://www.linkedin.com/oauth/v2/accessToken", status=400,
                   json={"error": "invalid_request"})
    r = client.get("/oauth/linkedin/callback", {"code": "BAD", "state": state})
    assert "linkedin=error" in r["Location"] and "token_exchange_failed" in r["Location"]
    assert not SocialAccount.objects.exists()


# ------------------------------------------------------- company pages
@responses.activate
def test_connect_with_organizations(api, client, linkedin_app, settings):
    settings.LINKEDIN_ORGANIZATIONS = True
    url = start(api)
    q = parse_qs(urlparse(url).query)
    assert "w_organization_social" in q["scope"][0] and "rw_organization_admin" in q["scope"][0]
    state = q["state"][0]
    responses.post("https://www.linkedin.com/oauth/v2/accessToken", json={
        "access_token": "AT", "expires_in": 5184000,
        "scope": "openid,profile,w_member_social,w_organization_social,rw_organization_admin"})
    responses.get("https://api.linkedin.com/v2/userinfo", json={"sub": "abc", "name": "Ibrahim"})
    acls = responses.get("https://api.linkedin.com/rest/organizationAcls", json={"elements": [
        {"role": "ADMINISTRATOR", "organization": "urn:li:organization:111", "state": "APPROVED"},
        {"role": "CONTENT_ADMINISTRATOR", "organizationTarget": "urn:li:organization:222", "state": "APPROVED"},
        {"role": "DIRECT_SPONSORED_CONTENT_POSTER", "organization": "urn:li:organization:333", "state": "APPROVED"},
    ], "paging": {"links": []}})
    responses.get("https://api.linkedin.com/rest/organizationsLookup?ids=List(111,222)",
                  json={"results": {"111": {"localizedName": "IYC"}, "222": {"localizedName": "Orqelo"}}})

    r = client.get("/oauth/linkedin/callback", {"code": "C", "state": state})

    assert parse_qs(urlparse(r["Location"]).query)["count"] == ["3"]
    accs = {a.external_id: a for a in SocialAccount.objects.filter(platform=Platform.LINKEDIN)}
    assert set(accs) == {AUTHOR, "urn:li:organization:111", "urn:li:organization:222"}
    assert accs["urn:li:organization:111"].display_name == "IYC"
    assert accs["urn:li:organization:222"].extra["kind"] == "organization"
    assert acls.calls[0].request.headers["X-Restli-Protocol-Version"] == "2.0.0"


@responses.activate
def test_org_listing_failure_keeps_profile(api, client, linkedin_app, settings):
    settings.LINKEDIN_ORGANIZATIONS = True
    state = parse_qs(urlparse(start(api)).query)["state"][0]
    responses.post("https://www.linkedin.com/oauth/v2/accessToken", json={
        "access_token": "AT", "expires_in": 100, "scope": "openid,w_member_social,w_organization_social"})
    responses.get("https://api.linkedin.com/v2/userinfo", json={"sub": "abc", "name": "I"})
    responses.get("https://api.linkedin.com/rest/organizationAcls", status=403, json={"message": "no"})
    r = client.get("/oauth/linkedin/callback", {"code": "C", "state": state})
    assert parse_qs(urlparse(r["Location"]).query)["count"] == ["1"]


@responses.activate
def test_posts_as_organization(tenant):
    org = SocialAccount.objects.create(tenant=tenant, platform=Platform.LINKEDIN,
                                       external_id="urn:li:organization:111", access_token="AT",
                                       extra={"kind": "organization"})
    posts = responses.post(f"{API}/posts", status=201, headers={"x-restli-id": "urn:li:share:9"})
    LinkedInAdapter(org).publish(target_for(tenant, org, "feed", []))
    assert body(posts.calls[0])["author"] == "urn:li:organization:111"


# ------------------------------------------------------------- link posts
def with_opts(t, **opts):
    t.options = opts
    t.save()
    return t


@responses.activate
def test_link_post_sends_article(tenant, li_account):
    posts = responses.post(f"{API}/posts", status=201, headers={"x-restli-id": "urn:li:share:9"})
    t = with_opts(target_for(tenant, li_account, "feed", []), link="https://acme.coffee/menu",
                  link_title="  Winter menu ", link_description="New drinks")
    LinkedInAdapter(li_account).publish(t)
    assert body(posts.calls[0])["content"] == {"article": {
        "source": "https://acme.coffee/menu", "title": "Winter menu", "description": "New drinks"}}


@responses.activate
def test_link_post_image_becomes_thumbnail(tenant, li_account, image, fake_storage):
    responses.post(f"{API}/images?action=initializeUpload", json={"value": {
        "uploadUrl": "https://www.linkedin.com/dms-uploads/t", "image": "urn:li:image:T"}})
    responses.put("https://www.linkedin.com/dms-uploads/t", status=201)
    posts = responses.post(f"{API}/posts", status=201, headers={"x-restli-id": "urn:li:share:10"})
    t = with_opts(target_for(tenant, li_account, "feed", [image]), link="https://acme.coffee", link_title="Acme")
    LinkedInAdapter(li_account).publish(t)
    art = body(posts.calls[0])["content"]["article"]
    assert art["thumbnail"] == "urn:li:image:T" and "media" not in body(posts.calls[0])["content"]


@pytest.mark.parametrize("opts,msg", [
    ({"link": "acme.coffee", "link_title": "x"}, "full web address"),
    ({"link": "javascript:alert(1)", "link_title": "x"}, "full web address"),
    ({"link": "https://acme.coffee"}, "title"),
])
def test_link_validation(tenant, li_account, opts, msg):
    with pytest.raises(PermanentError, match=msg):
        LinkedInAdapter(li_account).validate(with_opts(target_for(tenant, li_account, "feed", []), **opts))


def test_link_with_video_refused(tenant, li_account, video):
    t = with_opts(target_for(tenant, li_account, "feed", [video]), link="https://a.b", link_title="x")
    with pytest.raises(PermanentError, match="not a video"):
        LinkedInAdapter(li_account).validate(t)


@responses.activate
def test_image_alt_text(tenant, li_account, image, fake_storage):
    responses.post(f"{API}/images?action=initializeUpload", json={"value": {
        "uploadUrl": "https://www.linkedin.com/dms-uploads/a", "image": "urn:li:image:A"}})
    responses.put("https://www.linkedin.com/dms-uploads/a", status=201)
    posts = responses.post(f"{API}/posts", status=201, headers={"x-restli-id": "urn:li:share:11"})
    t = target_for(tenant, li_account, "feed", [image])
    PostMedia.objects.filter(post=t.post).update(alt_text="A latte")
    LinkedInAdapter(li_account).publish(t)
    assert body(posts.calls[0])["content"]["media"] == {"id": "urn:li:image:A", "altText": "A latte"}
