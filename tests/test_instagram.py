import pytest
import responses
from django.conf import settings

from apps.posts.models import Post, PostMedia, PostTarget
from apps.publishing.adapters import AuthError, PermanentError, RetryableError
from apps.publishing.adapters.instagram import InstagramAdapter

pytestmark = pytest.mark.django_db
IG = "17841400000000000"


def base():
    return f"https://graph.facebook.com/{settings.META_GRAPH_VERSION}"


def make_target(tenant, account, fmt, assets, caption="hello"):
    post = Post.objects.create(tenant=tenant, created_by="u1", format=fmt, caption=caption)
    for i, a in enumerate(assets):
        PostMedia.objects.create(post=post, asset=a, position=i)
    return PostTarget.objects.create(post=post, account=account)


@responses.activate
def test_single_image(tenant, ig_account, image):
    t = make_target(tenant, ig_account, "feed", [image])
    create = responses.post(f"{base()}/{IG}/media", json={"id": "C1"})
    responses.get(f"{base()}/C1", json={"status_code": "FINISHED"})
    responses.post(f"{base()}/{IG}/media_publish", json={"id": "M1"})
    responses.get(f"{base()}/M1", json={"permalink": "https://instagram.com/p/x"})

    r = InstagramAdapter(ig_account).publish(t)

    assert r.status == "published" and r.external_post_id == "M1"
    assert r.external_url == "https://instagram.com/p/x"
    body = create.calls[0].request.body
    assert "image_url=" in body and "caption=hello" in body and "access_token=IG-TOKEN" in body


@responses.activate
def test_reel_polls_then_publishes_without_recreating(tenant, ig_account, video):
    t = make_target(tenant, ig_account, "reel", [video])
    create = responses.post(f"{base()}/{IG}/media", json={"id": "C2"})
    responses.get(f"{base()}/C2", json={"status_code": "IN_PROGRESS"})

    r1 = InstagramAdapter(ig_account).publish(t)
    assert r1.status == "processing" and r1.state["container_id"] == "C2"
    assert "media_type=REELS" in create.calls[0].request.body

    responses.replace(responses.GET, f"{base()}/C2", json={"status_code": "FINISHED"})
    responses.post(f"{base()}/{IG}/media_publish", json={"id": "M2"})
    responses.get(f"{base()}/M2", json={"permalink": ""})
    t.state = r1.state
    r2 = InstagramAdapter(ig_account).publish(t)
    assert r2.status == "published"
    assert create.call_count == 1


@responses.activate
def test_story(tenant, ig_account, image):
    t = make_target(tenant, ig_account, "story", [image])
    create = responses.post(f"{base()}/{IG}/media", json={"id": "C3"})
    responses.get(f"{base()}/C3", json={"status_code": "FINISHED"})
    responses.post(f"{base()}/{IG}/media_publish", json={"id": "M3"})
    responses.get(f"{base()}/M3", json={})
    InstagramAdapter(ig_account).publish(t)
    body = create.calls[0].request.body
    assert "media_type=STORIES" in body and "caption" not in body


@responses.activate
def test_carousel(tenant, ig_account, image, video):
    t = make_target(tenant, ig_account, "carousel", [image, video])
    create = responses.post(f"{base()}/{IG}/media", json={"id": "X"})
    responses.get(f"{base()}/X", json={"status_code": "FINISHED"})
    responses.post(f"{base()}/{IG}/media_publish", json={"id": "M4"})
    responses.get(f"{base()}/M4", json={})
    InstagramAdapter(ig_account).publish(t)
    bodies = [c.request.body for c in create.calls]
    assert len(bodies) == 3  # two children + parent
    assert "is_carousel_item=true" in bodies[0] and "media_type=VIDEO" in bodies[1]
    assert "media_type=CAROUSEL" in bodies[2]


@responses.activate
def test_expired_token_is_auth_error(tenant, ig_account, image):
    t = make_target(tenant, ig_account, "feed", [image])
    responses.post(
        f"{base()}/{IG}/media",
        status=400,
        json={"error": {"code": 190, "message": "Error validating access token"}},
    )
    with pytest.raises(AuthError):
        InstagramAdapter(ig_account).publish(t)


@responses.activate
def test_rate_limit_is_retryable(tenant, ig_account, image):
    t = make_target(tenant, ig_account, "feed", [image])
    responses.post(f"{base()}/{IG}/media", status=400,
                   json={"error": {"code": 4, "message": "Application request limit reached"}})
    with pytest.raises(RetryableError):
        InstagramAdapter(ig_account).publish(t)


@responses.activate
def test_expired_container_resets_state(tenant, ig_account, image):
    t = make_target(tenant, ig_account, "feed", [image])
    t.state = {"container_id": "OLD"}
    responses.get(f"{base()}/OLD", json={"status_code": "EXPIRED"})
    with pytest.raises(RetryableError):
        InstagramAdapter(ig_account).publish(t)
    assert t.state == {}


def test_instagram_login_uses_instagram_host(ig_account):
    ig_account.extra = {"login_type": "instagram"}
    assert InstagramAdapter(ig_account).base_url.startswith("https://graph.instagram.com/")


@responses.activate
def test_ai_label_on_single_post(tenant, ig_account, image):
    t = make_target(tenant, ig_account, "feed", [image])
    t.options = {"ai_generated": True}
    t.save()
    create = responses.post(f"{base()}/{IG}/media", json={"id": "C"})
    responses.get(f"{base()}/C", json={"status_code": "FINISHED"})
    responses.post(f"{base()}/{IG}/media_publish", json={"id": "M"})
    responses.get(f"{base()}/M", json={})
    InstagramAdapter(ig_account).publish(t)
    assert "is_ai_generated=true" in create.calls[0].request.body


@responses.activate
def test_ai_label_only_on_carousel_parent(tenant, ig_account, image, video):
    t = make_target(tenant, ig_account, "carousel", [image, video])
    t.options = {"ai_generated": True}
    t.save()
    create = responses.post(f"{base()}/{IG}/media", json={"id": "X"})
    responses.get(f"{base()}/X", json={"status_code": "FINISHED"})
    responses.post(f"{base()}/{IG}/media_publish", json={"id": "M4"})
    responses.get(f"{base()}/M4", json={})
    InstagramAdapter(ig_account).publish(t)
    bodies = [c.request.body for c in create.calls]
    assert ["is_ai_generated" in b for b in bodies] == [False, False, True]


@responses.activate
def test_no_ai_label_by_default(tenant, ig_account, image):
    t = make_target(tenant, ig_account, "feed", [image])
    create = responses.post(f"{base()}/{IG}/media", json={"id": "C"})
    responses.get(f"{base()}/C", json={"status_code": "FINISHED"})
    responses.post(f"{base()}/{IG}/media_publish", json={"id": "M"})
    responses.get(f"{base()}/M", json={})
    InstagramAdapter(ig_account).publish(t)
    assert "is_ai_generated" not in create.calls[0].request.body


# ------------------------------------------------------------ media specs
from apps.posts.models import MediaAsset  # noqa: E402


def asset(tenant, **kw):
    base = dict(tenant=tenant, kind="image", storage_key="k", public_url="https://cdn/x",
                mime_type="image/jpeg", size_bytes=1000)
    return MediaAsset.objects.create(**{**base, **kw})


@pytest.mark.parametrize("kw,fmt,msg", [
    ({"mime_type": "image/png"}, "feed", "only accepts JPEG"),
    ({"width": 1000, "height": 1300}, "feed", "between 4:5"),           # taller than 4:5
    ({"width": 2000, "height": 1000}, "feed", "between 4:5"),           # wider than 1.91:1
    ({"kind": "video", "mime_type": "video/mp4", "duration_seconds": 2}, "reel", "3 seconds to 15 minutes"),
    ({"kind": "video", "mime_type": "video/mp4", "duration_seconds": 61}, "story", "3 seconds to 60 seconds"),
    ({"kind": "video", "mime_type": "video/mp4", "size_bytes": 101 * 1024 * 1024}, "story", "up to 100 MB"),
])
def test_instagram_media_specs(tenant, ig_account, kw, fmt, msg):
    t = make_target(tenant, ig_account, fmt, [asset(tenant, **kw)])
    with pytest.raises(PermanentError, match=msg):
        InstagramAdapter(ig_account).validate(t)


@pytest.mark.parametrize("kw,fmt", [
    ({"width": 1080, "height": 1350}, "feed"),     # exactly 4:5
    ({"width": 1910, "height": 1000}, "feed"),     # exactly 1.91:1
    ({"width": 1080, "height": 1920}, "story"),    # stories aren't ratio-limited
    ({}, "feed"),                                  # unknown size: not blocked
    ({"kind": "video", "mime_type": "video/mp4", "duration_seconds": 60, "size_bytes": 90 * 1024 * 1024}, "story"),
])
def test_instagram_media_specs_ok(tenant, ig_account, kw, fmt):
    InstagramAdapter(ig_account).validate(make_target(tenant, ig_account, fmt, [asset(tenant, **kw)]))


@responses.activate
def test_alt_text_on_images_not_stories(tenant, ig_account, image):
    t = make_target(tenant, ig_account, "carousel", [image, asset(tenant)])
    PostMedia.objects.filter(post=t.post, position=0).update(alt_text="A latte")
    create = responses.post(f"{base()}/{IG}/media", json={"id": "X"})
    responses.get(f"{base()}/X", json={"status_code": "FINISHED"})
    responses.post(f"{base()}/{IG}/media_publish", json={"id": "M"})
    responses.get(f"{base()}/M", json={})
    InstagramAdapter(ig_account).publish(t)
    bodies = [c.request.body for c in create.calls]
    assert "alt_text=A+latte" in bodies[0] and "alt_text" not in bodies[1] and "alt_text" not in bodies[2]

    s = make_target(tenant, ig_account, "story", [image])
    PostMedia.objects.filter(post=s.post).update(alt_text="A latte")
    assert "alt_text" not in InstagramAdapter(ig_account)._media_params(
        InstagramAdapter(ig_account).media_of(s.post)[0], story=True)


@responses.activate
def test_reel_cover_frame(tenant, ig_account, video):
    video.duration_seconds = 20
    video.save()
    t = make_target(tenant, ig_account, "reel", [video])
    t.options = {"cover_ms": 4500}
    t.save()
    create = responses.post(f"{base()}/{IG}/media", json={"id": "R"})
    responses.get(f"{base()}/R", json={"status_code": "FINISHED"})
    responses.post(f"{base()}/{IG}/media_publish", json={"id": "M"})
    responses.get(f"{base()}/M", json={})
    InstagramAdapter(ig_account).publish(t)
    assert "thumb_offset=4500" in create.calls[0].request.body


@pytest.mark.parametrize("cover,msg", [(-1, "milliseconds"), ("5", "milliseconds"), (True, "milliseconds"),
                                       (25000, "after the end")])
def test_reel_cover_validation(tenant, ig_account, video, cover, msg):
    video.duration_seconds = 20
    video.save()
    t = make_target(tenant, ig_account, "reel", [video])
    t.options = {"cover_ms": cover}
    with pytest.raises(PermanentError, match=msg):
        InstagramAdapter(ig_account).validate(t)


@responses.activate
def test_first_comment_after_publish_once(tenant, ig_account, image, settings):
    settings.INSTAGRAM_FIRST_COMMENT = True
    t = make_target(tenant, ig_account, "feed", [image])
    t.options = {"first_comment": "#coffee #beirut"}
    t.save()
    responses.post(f"{base()}/{IG}/media", json={"id": "C"})
    responses.get(f"{base()}/C", json={"status_code": "FINISHED"})
    pub = responses.post(f"{base()}/{IG}/media_publish", json={"id": "M"})
    responses.get(f"{base()}/M", json={"permalink": "https://instagram.com/p/x"})
    comment = responses.post(f"{base()}/M/comments", json={"id": "K1"})
    r = InstagramAdapter(ig_account).publish(t)
    assert r.status == "published" and r.note == "" and r.state["comment_id"] == "K1"
    assert "message=%23coffee+%23beirut" in comment.calls[0].request.body
    # a second run (e.g. the task is retried) neither republishes nor comments again
    r2 = InstagramAdapter(ig_account).publish(t)
    assert pub.call_count == 1 and comment.call_count == 1 and r2.external_post_id == "M"


@responses.activate
def test_first_comment_failure_doesnt_fail_publish(tenant, ig_account, image, settings):
    settings.INSTAGRAM_FIRST_COMMENT = True
    t = make_target(tenant, ig_account, "feed", [image])
    t.options = {"first_comment": "#hi"}
    t.save()
    responses.post(f"{base()}/{IG}/media", json={"id": "C"})
    responses.get(f"{base()}/C", json={"status_code": "FINISHED"})
    responses.post(f"{base()}/{IG}/media_publish", json={"id": "M"})
    responses.get(f"{base()}/M", json={})
    responses.post(f"{base()}/M/comments", status=403,
                   json={"error": {"message": "(#10) Application does not have permission", "code": 10}})
    r = InstagramAdapter(ig_account).publish(t)
    assert r.status == "published" and "first comment wasn't added" in r.note


def test_first_comment_validation(tenant, ig_account, image, settings):
    t = make_target(tenant, ig_account, "feed", [image])
    t.options = {"first_comment": "#x"}
    settings.INSTAGRAM_FIRST_COMMENT = False
    with pytest.raises(PermanentError, match="aren't turned on"):
        InstagramAdapter(ig_account).validate(t)
    settings.INSTAGRAM_FIRST_COMMENT = True
    t.options = {"first_comment": "x" * 2201}
    with pytest.raises(PermanentError, match="2200"):
        InstagramAdapter(ig_account).validate(t)
    story = make_target(tenant, ig_account, "story", [image])
    story.options = {"first_comment": "#x"}
    with pytest.raises(PermanentError, match="Stories"):
        InstagramAdapter(ig_account).validate(story)


@responses.activate
def test_comment_note_reaches_timeline(tenant, ig_account, image, settings):
    from apps.posts.models import PostActivity
    from apps.publishing.tasks import publish_target
    settings.INSTAGRAM_FIRST_COMMENT = True
    t = make_target(tenant, ig_account, "feed", [image])
    t.options = {"first_comment": "#hi"}
    t.status = "queued"
    t.save()
    responses.post(f"{base()}/{IG}/media", json={"id": "C"})
    responses.get(f"{base()}/C", json={"status_code": "FINISHED"})
    responses.post(f"{base()}/{IG}/media_publish", json={"id": "M"})
    responses.get(f"{base()}/M", json={})
    responses.post(f"{base()}/M/comments", status=500, json={"error": {"message": "boom"}})
    assert publish_target(t.id) == "published"
    act = PostActivity.objects.get(post=t.post, action="published")
    assert "first comment" in act.detail["note"]
