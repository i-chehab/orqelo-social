from datetime import timedelta
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.utils import timezone

from apps.accounts.models import SocialAccount
from apps.posts.models import Post, PostTarget
from apps.tenants.models import Tenant

from .conftest import make_token

pytestmark = pytest.mark.django_db
S = PostTarget.Status
LATER = lambda: (timezone.now() + timedelta(hours=2)).isoformat()  # noqa: E731


def test_requires_token(client):
    assert client.get("/api/v1/posts/").status_code in (401, 403)


def test_rejects_bad_token(client):
    bad = make_token(aud="someone-else")
    r = client.get("/api/v1/posts/", HTTP_AUTHORIZATION=f"Bearer {bad}")
    assert r.status_code == 401


def test_first_request_creates_tenant(api):
    assert api("new-tenant").get("/api/v1/posts/").status_code == 200
    assert Tenant.objects.filter(external_id="new-tenant").exists()


def test_tokens_encrypted_at_rest(ig_account):
    with connection.cursor() as cur:
        cur.execute("select access_token from accounts_socialaccount where id=%s", [ig_account.id])
        raw = cur.fetchone()[0]
    assert raw != "IG-TOKEN" and raw.startswith("gAAAAA")
    assert SocialAccount.objects.get(id=ig_account.id).access_token == "IG-TOKEN"


def test_account_list_hides_tokens(api, ig_account):
    body = api().get("/api/v1/accounts/").json()["results"][0]
    assert "access_token" not in body and body["platform"] == "instagram"


def test_create_scheduled_post(api, ig_account, image):
    r = api().post(
        "/api/v1/posts/",
        {"caption": "hi", "format": "feed", "account_ids": [ig_account.id],
         "media_ids": [image.id], "scheduled_at": LATER()},
        format="json",
    )
    assert r.status_code == 201, r.json()
    t = PostTarget.objects.get()
    assert t.status == S.SCHEDULED and t.publish_at is not None


def test_draft_when_no_schedule(api, ig_account, image):
    r = api().post(
        "/api/v1/posts/",
        {"caption": "hi", "account_ids": [ig_account.id], "media_ids": [image.id]},
        format="json",
    )
    assert r.status_code == 201
    assert PostTarget.objects.get().status == S.DRAFT


def test_adapter_validation_blocks_scheduling(api, ig_account, stub_account, image):
    r = api().post(
        "/api/v1/posts/",
        {"caption": "x", "account_ids": [ig_account.id, stub_account.id],
         "media_ids": [image.id], "scheduled_at": LATER()},
        format="json",
    )
    assert r.status_code == 400
    assert str(stub_account.id) in r.json()["targets"]
    assert not Post.objects.exists()  # rolled back


def test_reel_requires_video(api, ig_account, image):
    r = api().post(
        "/api/v1/posts/",
        {"format": "reel", "account_ids": [ig_account.id], "media_ids": [image.id],
         "scheduled_at": LATER()},
        format="json",
    )
    assert r.status_code == 400


def test_tenant_isolation(api, ig_account, image):
    # Tenant t2 can't target t1's account or see t1's posts.
    r = api("t2").post(
        "/api/v1/posts/", {"account_ids": [ig_account.id]}, format="json"
    )
    assert r.status_code == 400
    api().post("/api/v1/posts/", {"account_ids": [ig_account.id], "media_ids": [image.id]},
               format="json")
    assert api("t2").get("/api/v1/posts/").json()["count"] == 0
    post_id = Post.objects.get().id
    assert api("t2").get(f"/api/v1/posts/{post_id}/").status_code == 404


def test_cancel(api, ig_account, image):
    pid = api().post(
        "/api/v1/posts/",
        {"account_ids": [ig_account.id], "media_ids": [image.id], "scheduled_at": LATER()},
        format="json",
    ).json()["id"]
    assert api().post(f"/api/v1/posts/{pid}/cancel/").status_code == 200
    assert PostTarget.objects.get().status == S.CANCELLED


def test_cannot_edit_published(api, ig_account, image):
    pid = api().post(
        "/api/v1/posts/", {"account_ids": [ig_account.id], "media_ids": [image.id]}, format="json"
    ).json()["id"]
    PostTarget.objects.update(status=S.PUBLISHED)
    r = api().patch(f"/api/v1/posts/{pid}/", {"caption": "new"}, format="json")
    assert r.status_code == 400


def test_publish_now_validation_failure_rolls_back(api, stub_account, image):
    pid = api().post(
        "/api/v1/posts/", {"account_ids": [stub_account.id], "media_ids": [image.id]}, format="json"
    ).json()["id"]
    r = api().post(f"/api/v1/posts/{pid}/publish-now/")
    assert r.status_code == 400
    assert Post.objects.get(id=pid).scheduled_at is None


def test_media_upload(api, tenant):
    from tests.test_probe import jpeg
    f = SimpleUploadedFile("a.jpg", jpeg(1080, 1080), content_type="image/jpeg")
    with mock.patch("apps.posts.storage.upload", return_value=("t1/x.jpg", "https://cdn/t1/x.jpg")):
        r = api().post("/api/v1/media/", {"file": f}, format="multipart")
    assert r.status_code == 201, r.json()
    assert r.json()["kind"] == "image"


def test_media_upload_rejects_type(api, tenant):
    f = SimpleUploadedFile("a.gif", b"GIF89a", content_type="image/gif")
    assert api().post("/api/v1/media/", {"file": f}, format="multipart").status_code == 400


def test_openapi_schema_public(client):
    assert client.get("/api/schema/").status_code == 200


def test_list_filters(api, ig_account, image):
    c = api()
    soon = (timezone.now() + timedelta(days=1)).isoformat()
    later = (timezone.now() + timedelta(days=40)).isoformat()
    for when in (soon, later, None):
        c.post("/api/v1/posts/", {"account_ids": [ig_account.id], "media_ids": [image.id],
                                  **({"scheduled_at": when} if when else {})}, format="json")
    window = {"from": timezone.now().isoformat(),
              "to": (timezone.now() + timedelta(days=7)).isoformat()}
    assert c.get("/api/v1/posts/", window).json()["count"] == 1
    assert c.get("/api/v1/posts/", {"unscheduled": "true"}).json()["count"] == 1
    assert c.get("/api/v1/posts/", {"status": "scheduled"}).json()["count"] == 2
    assert c.get("/api/v1/posts/", {"from": "nope"}).status_code == 400
    assert c.get("/api/v1/posts/", {"page_size": 1}).json()["next"]


def test_dev_token_command(settings):
    from io import StringIO

    from django.core.management import call_command
    settings.DEBUG = True
    out = StringIO()
    call_command("dev_token", "--tenant", "x", stdout=out)
    assert out.getvalue().count(".") == 2


def test_healthz(client):
    assert client.get("/healthz").json() == {"ok": True}


def test_cors_only_for_allowed_origins(client, settings):
    settings.CORS_ALLOWED_ORIGINS = ["https://app.orqelo.com"]
    ok = client.options("/api/v1/posts/", HTTP_ORIGIN="https://app.orqelo.com",
                        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET")
    assert ok["access-control-allow-origin"] == "https://app.orqelo.com"
    bad = client.options("/api/v1/posts/", HTTP_ORIGIN="https://evil.com",
                         HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET")
    assert "access-control-allow-origin" not in bad


def test_rate_limit_is_per_tenant(api, settings):
    from rest_framework.throttling import SimpleRateThrottle
    rates = {**settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "tenant": "3/min"}
    with mock.patch.object(SimpleRateThrottle, "THROTTLE_RATES", rates):
        a, b = api("ta"), api("tb")
        assert [a.get("/api/v1/posts/").status_code for _ in range(4)] == [200, 200, 200, 429]
        assert b.get("/api/v1/posts/").status_code == 200  # other tenant unaffected


def test_media_library_filters_and_delete(api, tenant, ig_account, image, video):
    c = api()
    c.post("/api/v1/posts/", {"account_ids": [ig_account.id], "media_ids": [image.id]}, format="json")
    items = {m["id"]: m for m in c.get("/api/v1/media/").json()["results"]}
    assert items[image.id]["used_in"] == 1 and items[video.id]["used_in"] == 0
    assert [m["id"] for m in c.get("/api/v1/media/", {"unused": "true"}).json()["results"]] == [video.id]
    assert [m["id"] for m in c.get("/api/v1/media/", {"kind": "image"}).json()["results"]] == [image.id]

    r = c.delete(f"/api/v1/media/{image.id}/")
    assert r.status_code == 400 and "used in 1" in r.json()["detail"]
    with mock.patch("apps.posts.storage.delete") as delete:
        assert c.delete(f"/api/v1/media/{video.id}/").status_code == 204
    delete.assert_called_once_with(video.storage_key)
    assert api("t2").delete(f"/api/v1/media/{image.id}/").status_code == 404


def test_integer_tenant_id_from_orqelo(client):
    tok = make_token(tenant_id=4821, user_id="77")
    r = client.get("/api/v1/posts/", HTTP_AUTHORIZATION=f"Bearer {tok}")
    assert r.status_code == 200
    assert Tenant.objects.filter(external_id="4821").exists()


def test_request_id_echoed_or_generated(api):
    r = api().get("/api/v1/posts/", HTTP_X_REQUEST_ID="orq-abc.123")
    assert r["X-Request-ID"] == "orq-abc.123"
    r = api().get("/api/v1/posts/", HTTP_X_REQUEST_ID="bad id\nwith newline")
    assert r["X-Request-ID"] != "bad id\nwith newline" and len(r["X-Request-ID"]) == 32


def test_production_redirects_browser_routes_not_service_calls(client, settings):
    import re
    settings.SECURE_SSL_REDIRECT = True
    settings.SECURE_REDIRECT_EXEMPT = [r"^healthz$", r"^metrics$", r"^api/"]
    assert client.get("/api/v1/posts/").status_code == 401      # served over http
    assert client.get("/healthz").status_code == 200
    r = client.get("/oauth/meta/callback")
    assert r.status_code == 301 and r["Location"].startswith("https://")
    from django.conf import settings as real
    # the exemptions in settings.py match what this test assumes
    src = open(real.BASE_DIR / "config" / "settings.py").read()
    assert re.search(r'SECURE_REDIRECT_EXEMPT = \[r"\^healthz\$", r"\^metrics\$", r"\^api/"\]', src)


def test_business_timezone_from_token(client):
    c = lambda tz: client.get("/api/v1/config/", HTTP_AUTHORIZATION=f"Bearer {make_token(tz=tz)}")
    assert c("Asia/Beirut").json()["timezone"] == "Asia/Beirut"
    assert Tenant.objects.get(external_id="t1").timezone == "Asia/Beirut"
    assert c("Not/AZone").json()["timezone"] == "Asia/Beirut"       # invalid: ignored
    assert c("Asia/Dubai").json()["timezone"] == "Asia/Dubai"        # changes follow Orqelo


def test_attention_counts(api, tenant, ig_account, li_account):
    from apps.posts.models import Post
    old = timezone.now() - timedelta(days=10)
    for i, (status, when) in enumerate([("failed", None), ("failed", None), ("failed", old), ("published", None)]):
        p = Post.objects.create(tenant=tenant, created_by="u1", caption=str(i))
        t = PostTarget.objects.create(post=p, account=ig_account, status=status)
        if when:
            PostTarget.objects.filter(id=t.id).update(updated_at=when)
    # a post failing on two accounts counts once
    p = Post.objects.create(tenant=tenant, created_by="u1", caption="two")
    PostTarget.objects.create(post=p, account=ig_account, status="failed")
    PostTarget.objects.create(post=p, account=li_account, status="failed")
    SocialAccount.objects.filter(id=li_account.id).update(status="needs_reauth")
    body = api().get("/api/v1/attention/").json()
    assert body["failed_posts"] == 3
    assert body["reconnect"] == [{"id": li_account.id, "platform": "linkedin", "display_name": "Ibrahim"}]
    assert body["total"] == 4
    assert api("t2").get("/api/v1/attention/").json()["total"] == 0


# ------------------------------------------------------ search and bulk
def _post(tenant, account, caption, status="scheduled", override=""):
    from apps.posts.models import Post
    p = Post.objects.create(tenant=tenant, created_by="u1", caption=caption)
    PostTarget.objects.create(post=p, account=account, status=status, caption_override=override)
    return p


def test_search_and_account_filter(api, tenant, ig_account, li_account):
    a = _post(tenant, ig_account, "Winter blend is here")
    b = _post(tenant, li_account, "Hiring a barista", override="WINTER hiring")
    _post(tenant, li_account, "Something else")
    ids = lambda qs: sorted(x["id"] for x in api().get("/api/v1/posts/" + qs).json()["results"])
    assert ids("?q=winter") == sorted([a.id, b.id])
    assert ids(f"?q=winter&account={li_account.id}") == [b.id]
    assert api().get("/api/v1/posts/?account=x").status_code == 400


def test_bulk_cancel_and_delete(api, tenant, ig_account):
    from apps.posts.models import Post, PostActivity
    s1, s2 = _post(tenant, ig_account, "a"), _post(tenant, ig_account, "b")
    pub = _post(tenant, ig_account, "c", status="published")
    other = _post(Tenant.objects.create(external_id="t9"), ig_account, "x")
    r = api().post("/api/v1/posts/bulk/", {"action": "cancel", "ids": [s1.id, pub.id, other.id]}, format="json").json()
    assert r["done"] == [s1.id]
    assert set(r["skipped"]) == {str(pub.id), str(other.id)}
    assert PostActivity.objects.filter(post=s1, action="cancelled").exists()
    r = api().post("/api/v1/posts/bulk/", {"action": "delete", "ids": [s1.id, s2.id, pub.id]}, format="json").json()
    assert r["done"] == [s1.id, s2.id] and "published" in r["skipped"][str(pub.id)]
    assert set(Post.objects.values_list("id", flat=True)) == {pub.id, other.id}


@pytest.mark.parametrize("body", [
    {"action": "nuke", "ids": [1]}, {"action": "cancel", "ids": []},
    {"action": "cancel", "ids": list(range(101))}, {"action": "cancel", "ids": ["1"]},
])
def test_bulk_validation(api, body):
    assert api().post("/api/v1/posts/bulk/", body, format="json").status_code == 400
