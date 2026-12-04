import json
from unittest import mock
from urllib.parse import parse_qs

import pytest
import responses
from django.conf import settings

from apps.accounts.models import Platform, SocialAccount
from apps.posts.models import MediaAsset, Post, PostMedia, PostTarget
from apps.publishing.adapters import AuthError, PermanentError
from apps.publishing.adapters.facebook import FacebookPageAdapter

pytestmark = pytest.mark.django_db
PAGE = "1000001"
RUPLOAD = "https://rupload.facebook.com/video-upload/v26.0/V1"


def g(path=""):
    return f"https://graph.facebook.com/{settings.META_GRAPH_VERSION}/{path}"


def form(call):
    return {k: v[0] for k, v in parse_qs(call.request.body).items()}


@pytest.fixture
def page(tenant):
    return SocialAccount.objects.create(
        tenant=tenant, platform=Platform.FACEBOOK, external_id=PAGE,
        display_name="Acme Page", access_token="PAGE-TOKEN",
    )


def target_for(tenant, page, fmt, assets, caption="hello", options=None):
    post = Post.objects.create(tenant=tenant, created_by="u1", format=fmt, caption=caption)
    for i, a in enumerate(assets):
        PostMedia.objects.create(post=post, asset=a, position=i)
    return PostTarget.objects.create(post=post, account=page, options=options or {})


def permalink(obj_id, url="https://facebook.com/x"):
    responses.get(g(obj_id), json={"permalink_url": url})


@responses.activate
def test_text_post_with_link(tenant, page):
    feed = responses.post(g(f"{PAGE}/feed"), json={"id": f"{PAGE}_1"})
    permalink(f"{PAGE}_1")
    t = target_for(tenant, page, "feed", [], options={"link": "https://orqelo.com"})
    r = FacebookPageAdapter(page).publish(t)
    assert r.status == "published" and r.external_post_id == f"{PAGE}_1"
    assert form(feed.calls[0]) == {
        "message": "hello", "link": "https://orqelo.com", "access_token": "PAGE-TOKEN"
    }


@responses.activate
def test_single_photo(tenant, page, image):
    photos = responses.post(g(f"{PAGE}/photos"), json={"id": "P1", "post_id": f"{PAGE}_2"})
    permalink(f"{PAGE}_2")
    r = FacebookPageAdapter(page).publish(target_for(tenant, page, "feed", [image]))
    assert r.external_post_id == f"{PAGE}_2"
    body = form(photos.calls[0])
    assert body["url"] == image.public_url and body["message"] == "hello"


@responses.activate
def test_multi_photo(tenant, page, image):
    second = MediaAsset.objects.create(
        tenant=tenant, kind="image", storage_key="k2", public_url="https://cdn/b.jpg",
        mime_type="image/jpeg",
    )
    photos = responses.post(g(f"{PAGE}/photos"), json={"id": "PX"})
    feed = responses.post(g(f"{PAGE}/feed"), json={"id": f"{PAGE}_3"})
    permalink(f"{PAGE}_3")
    FacebookPageAdapter(page).publish(target_for(tenant, page, "carousel", [image, second]))
    assert photos.call_count == 2
    assert all(form(c)["published"] == "false" for c in photos.calls)
    body = form(feed.calls[0])
    assert json.loads(body["attached_media[0]"]) == {"media_fbid": "PX"}
    assert "attached_media[1]" in body and body["message"] == "hello"


@responses.activate
def test_photo_story(tenant, page, image):
    responses.post(g(f"{PAGE}/photos"), json={"id": "P9"})
    story = responses.post(g(f"{PAGE}/photo_stories"), json={"success": True, "post_id": 77})
    r = FacebookPageAdapter(page).publish(target_for(tenant, page, "story", [image]))
    assert r.status == "published" and r.external_post_id == "77"
    assert form(story.calls[0])["photo_id"] == "P9"


@responses.activate
def test_video_story(tenant, page, video):
    vs = responses.post(g(f"{PAGE}/video_stories"), json={"video_id": "V1", "upload_url": RUPLOAD})
    up = responses.post(RUPLOAD, json={"success": True})
    t = target_for(tenant, page, "story", [video])
    # second call to the same endpoint is the finish phase
    responses.post(g(f"{PAGE}/video_stories"), json={"success": True, "post_id": 88})
    r = FacebookPageAdapter(page).publish(t)
    assert r.external_post_id == "88"
    assert up.calls[0].request.headers["file_url"] == video.public_url
    assert up.calls[0].request.headers["Authorization"] == "OAuth PAGE-TOKEN"
    assert form(vs.calls[0])["upload_phase"] == "start"


@responses.activate
def test_reel_polls_until_published(tenant, page, video):
    responses.post(g(f"{PAGE}/video_reels"), json={"video_id": "V1", "upload_url": RUPLOAD})
    up = responses.post(RUPLOAD, json={"success": True})
    t = target_for(tenant, page, "reel", [video])
    responses.post(g(f"{PAGE}/video_reels"), json={"success": True})
    responses.get(g("V1"), json={"status": {
        "uploading_phase": {"status": "complete"},
        "processing_phase": {"status": "in_progress"},
        "publishing_phase": {"status": "not_started"},
    }})

    r1 = FacebookPageAdapter(page).publish(t)
    assert r1.status == "processing" and r1.state["finished"] is True

    responses.replace(responses.GET, g("V1"),
                      json={"status": {"publishing_phase": {"status": "complete"}}})
    responses.get(g("V1"), json={"permalink_url": "/reel/V1"})
    t.state = r1.state
    r2 = FacebookPageAdapter(page).publish(t)
    assert r2.status == "published" and r2.external_post_id == "V1"
    assert up.call_count == 1  # no re-upload on resume


@responses.activate
def test_reel_processing_error(tenant, page, video):
    t = target_for(tenant, page, "reel", [video])
    t.state = {"video_id": "V1", "upload_url": RUPLOAD, "uploaded": True, "finished": True}
    responses.get(g("V1"), json={"status": {"processing_phase": {"status": "error"}}})
    with pytest.raises(PermanentError):
        FacebookPageAdapter(page).publish(t)


def test_feed_video_needs_user_token(tenant, page, video):
    with pytest.raises(PermanentError, match="Reconnect Meta"):
        FacebookPageAdapter(page).validate(target_for(tenant, page, "feed", [video]))


def test_feed_video_needs_mp4(tenant, page, video):
    page.secondary_token = "USER-TOKEN"
    video.mime_type = "video/quicktime"
    video.save()
    with pytest.raises(PermanentError, match="MP4"):
        FacebookPageAdapter(page).validate(target_for(tenant, page, "feed", [video]))


class FakeStream:
    def __init__(self, data):
        self.data = data

    def read(self, *a):
        d, self.data = self.data, b""
        return d

    def close(self):
        pass


@responses.activate
def test_feed_video_resumable_upload(tenant, page, video, settings):
    settings.META_APP_ID = "APP1"
    page.secondary_token = "USER-TOKEN"
    page.save()
    video.size_bytes = 1234
    video.save()
    start = responses.post(g("APP1/uploads"), json={"id": "upload:S1"})
    up = responses.post(g("upload:S1"), json={"h": "2:HANDLE"})
    pub = responses.post(
        f"https://graph-video.facebook.com/{settings.META_GRAPH_VERSION}/{PAGE}/videos",
        json={"id": "V9"})
    permalink("V9", "/watch/?v=V9")
    t = target_for(tenant, page, "feed", [video], caption="Winter blend\nNow in store")
    with mock.patch("apps.posts.storage.open_stream", return_value=FakeStream(b"x" * 1234)) as st:
        r = FacebookPageAdapter(page).publish(t)

    assert r.status == "published" and r.external_post_id == "V9"
    assert r.external_url == "https://www.facebook.com/watch/?v=V9"
    sb = form(start.calls[0])
    assert sb["file_length"] == "1234" and sb["file_type"] == "video/mp4"
    assert sb["access_token"] == "USER-TOKEN"  # user token, not the Page token
    h = up.calls[0].request.headers
    assert h["Authorization"] == "OAuth USER-TOKEN" and h["file_offset"] == "0"
    st.assert_called_once_with(video.storage_key, 0)
    pb = form(pub.calls[0])
    assert pb["fbuploader_video_file_chunk"] == "2:HANDLE" and pb["access_token"] == "PAGE-TOKEN"
    assert pb["title"] == "Winter blend" and pb["description"] == "Winter blend\nNow in store"


@responses.activate
def test_feed_video_resumes_from_server_offset(tenant, page, video, settings):
    settings.META_APP_ID = "APP1"
    page.secondary_token = "USER-TOKEN"
    video.size_bytes = 1234
    video.save()
    t = target_for(tenant, page, "feed", [video])
    t.state = {"upload_session": "upload:S1"}
    responses.get(g("upload:S1"), json={"id": "upload:S1", "file_offset": 1000})
    up = responses.post(g("upload:S1"), json={"h": "2:H"})
    responses.post(f"https://graph-video.facebook.com/{settings.META_GRAPH_VERSION}/{PAGE}/videos",
                   json={"id": "V1"})
    permalink("V1")
    with mock.patch("apps.posts.storage.open_stream", return_value=FakeStream(b"x" * 234)) as st:
        FacebookPageAdapter(page).publish(t)
    st.assert_called_once_with(video.storage_key, 1000)
    assert up.calls[0].request.headers["file_offset"] == "1000"


def test_long_video_story_rejected(tenant, page, video):
    video.duration_seconds = 75
    video.save()
    with pytest.raises(PermanentError, match="60 seconds"):
        FacebookPageAdapter(page).validate(target_for(tenant, page, "story", [video]))


def test_multi_photo_rejects_video(tenant, page, image, video):
    with pytest.raises(PermanentError, match="images only"):
        FacebookPageAdapter(page).validate(target_for(tenant, page, "carousel", [image, video]))


@responses.activate
def test_expired_page_token(tenant, page):
    responses.post(g(f"{PAGE}/feed"), status=400,
                   json={"error": {"code": 190, "message": "Session has expired"}})
    with pytest.raises(AuthError):
        FacebookPageAdapter(page).publish(target_for(tenant, page, "feed", []))



@responses.activate
def test_expired_user_token_does_not_flag_page(tenant, page, video, settings):
    settings.META_APP_ID = "APP1"
    page.secondary_token = "OLD-USER"
    video.size_bytes = 10
    video.save()
    responses.post(g("APP1/uploads"), status=400,
                   json={"error": {"code": 190, "message": "Session has expired"}})
    with pytest.raises(PermanentError, match="reconnect Meta") as exc:
        FacebookPageAdapter(page).publish(target_for(tenant, page, "feed", [video]))
    assert not isinstance(exc.value, AuthError)


def test_reel_minimum_resolution(tenant, page, video):
    from apps.publishing.adapters import PermanentError
    from apps.publishing.adapters.facebook import FacebookPageAdapter
    video.width, video.height, video.duration_seconds = 480, 854, 20
    video.save()
    with pytest.raises(PermanentError, match="540×960"):
        FacebookPageAdapter(page).validate(target_for(tenant, page, "reel", [video]))
    video.width, video.height = 1080, 1920
    video.save()
    FacebookPageAdapter(page).validate(target_for(tenant, page, "reel", [video]))


def test_link_with_media_refused_and_bad_link(tenant, page, image):
    from apps.publishing.adapters import PermanentError
    from apps.publishing.adapters.facebook import FacebookPageAdapter
    with pytest.raises(PermanentError, match="can't also have an image"):
        FacebookPageAdapter(page).validate(target_for(tenant, page, "feed", [image], options={"link": "https://a.b"}))
    with pytest.raises(PermanentError, match="full web address"):
        FacebookPageAdapter(page).validate(target_for(tenant, page, "feed", [], options={"link": "a.b"}))


@responses.activate
def test_photo_alt_text(tenant, page, image):
    from apps.posts.models import PostMedia
    from apps.publishing.adapters.facebook import FacebookPageAdapter
    t = target_for(tenant, page, "feed", [image])
    PostMedia.objects.filter(post=t.post).update(alt_text="Our new cafe")
    call = responses.post(g(f"{page.external_id}/photos"), json={"id": "PH", "post_id": "P_1"})
    permalink("P_1")
    FacebookPageAdapter(page).publish(t)
    assert form(call.calls[0])["alt_text_custom"] == "Our new cafe"
