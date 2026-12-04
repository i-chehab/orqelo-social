import json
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


def test_feed_video_rejected(tenant, page, video):
    with pytest.raises(PermanentError, match="reel"):
        FacebookPageAdapter(page).validate(target_for(tenant, page, "feed", [video]))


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
