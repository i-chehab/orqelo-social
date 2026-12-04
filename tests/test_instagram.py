import pytest
import responses
from django.conf import settings

from apps.posts.models import Post, PostMedia, PostTarget
from apps.publishing.adapters import AuthError, RetryableError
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
