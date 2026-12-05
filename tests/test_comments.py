"""Comments inbox: sync from Facebook / Instagram / YouTube and reply."""
from datetime import timedelta
from unittest import mock

import pytest
import responses
from django.conf import settings as dj
from django.utils import timezone

from apps.accounts.models import Platform, SocialAccount
from apps.comments.models import Comment
from apps.comments.sync import sync_all
from apps.posts.models import Post, PostTarget

pytestmark = pytest.mark.django_db
G = f"https://graph.facebook.com/{dj.META_GRAPH_VERSION}"
YT = "https://www.googleapis.com/youtube/v3"


@pytest.fixture(autouse=True)
def on(settings):
    settings.COMMENTS_INBOX = True


def published(tenant, account, ext, days=1):
    post = Post.objects.create(tenant=tenant, created_by="u", caption=f"Post {ext}")
    return PostTarget.objects.create(post=post, account=account, status="published", external_post_id=ext,
                                     published_at=timezone.now() - timedelta(days=days))


@pytest.fixture
def page(tenant):
    return SocialAccount.objects.create(tenant=tenant, platform=Platform.FACEBOOK, external_id="PAGE1",
                                        display_name="Acme Page", access_token="PT")


@pytest.fixture
def yt(tenant):
    return SocialAccount.objects.create(tenant=tenant, platform=Platform.YOUTUBE, external_id="UC1",
                                        display_name="Acme TV", access_token="YT",
                                        token_expires_at=timezone.now() + timedelta(hours=1))


@responses.activate
def test_sync_three_platforms(tenant, page, ig_account, yt, li_account):
    published(tenant, page, "PAGE1_9")
    published(tenant, ig_account, "IGM1")
    published(tenant, yt, "VID1")
    published(tenant, li_account, "urn:li:share:1")     # not supported: skipped
    published(tenant, page, "PAGE1_old", days=30)        # too old: skipped
    responses.get(f"{G}/PAGE1_9/comments", json={"data": [
        {"id": "C1", "message": "Open on Sunday?", "created_time": "2026-12-01T10:00:00+0000", "from": {"id": "77", "name": "Rana"}},
        {"id": "C2", "message": "Yes!", "created_time": "2026-12-01T11:00:00+0000", "from": {"id": "PAGE1", "name": "Acme Page"}},
    ]})
    responses.get(f"{G}/IGM1/comments", json={"data": [
        {"id": "I1", "text": "😍", "timestamp": "2026-12-02T09:00:00+0000", "username": "lina.b"}]})
    responses.get(f"{YT}/commentThreads", json={"items": [{"snippet": {"topLevelComment": {"id": "Y1", "snippet": {
        "textOriginal": "Recipe please", "authorDisplayName": "@sam", "publishedAt": "2026-12-03T08:00:00Z",
        "authorChannelId": {"value": "UCX"}}}}}]})
    stats = sync_all()
    assert stats == {"targets": 3, "new": 4, "errors": 0}
    assert sync_all()["new"] == 0  # idempotent
    assert Comment.objects.get(external_id="C2").from_us and Comment.objects.get(external_id="C2").state == "done"
    yt_call = [c for c in responses.calls if c.request.url.startswith(YT)][0]
    assert "videoId=VID1" in yt_call.request.url and yt_call.request.headers["Authorization"] == "Bearer YT"


@responses.activate
def test_inbox_reply_and_mark(api, tenant, page, yt):
    t = published(tenant, page, "PAGE1_9")
    c = Comment.objects.create(tenant=tenant, target=t, external_id="C1", author_name="Rana", text="Open Sunday?",
                               commented_at=timezone.now())
    body = api().get("/api/v1/comments/").json()
    assert [x["text"] for x in body["results"]] == ["Open Sunday?"] and body["results"][0]["platform"] == "facebook"
    reply = responses.post(f"{G}/C1/comments", json={"id": "C1_R"})
    r = api().post(f"/api/v1/comments/{c.id}/reply/", {"text": "Yes, 9 to 5!"}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["state"] == "replied" and r.json()["replies"][0]["text"] == "Yes, 9 to 5!"
    assert "message=Yes%2C+9+to+5%21" in reply.calls[0].request.body
    assert api().get("/api/v1/comments/").json()["results"] == []
    assert len(api().get("/api/v1/comments/?state=all").json()["results"]) == 1  # our reply isn't listed
    r = api().post(f"/api/v1/comments/{c.id}/mark/", {"state": "open"}, format="json")
    assert r.json()["state"] == "open"
    assert api("t2").post(f"/api/v1/comments/{c.id}/mark/", {"state": "done"}, format="json").status_code == 404

    # YouTube reply body
    vt = published(tenant, yt, "VID1")
    yc = Comment.objects.create(tenant=tenant, target=vt, external_id="Y1", text="Recipe?")
    ins = responses.post(f"{YT}/comments", json={"id": "Y1.R"})
    assert api().post(f"/api/v1/comments/{yc.id}/reply/", {"text": "Soon"}, format="json").status_code == 200
    import json
    assert json.loads(ins.calls[0].request.body) == {"snippet": {"parentId": "Y1", "textOriginal": "Soon"}}


@responses.activate
def test_reply_errors(api, tenant, page):
    t = published(tenant, page, "PAGE1_9")
    c = Comment.objects.create(tenant=tenant, target=t, external_id="C1", text="x")
    assert api().post(f"/api/v1/comments/{c.id}/reply/", {"text": " "}, format="json").status_code == 400
    responses.post(f"{G}/C1/comments", status=400, json={"error": {"code": 10, "message": "(#10) Permission denied"}})
    r = api().post(f"/api/v1/comments/{c.id}/reply/", {"text": "hi"}, format="json")
    assert r.status_code == 502 and "Permission denied" in r.json()["detail"]
    responses.replace(responses.POST, f"{G}/C1/comments", status=400, json={"error": {"code": 190, "message": "expired"}})
    assert api().post(f"/api/v1/comments/{c.id}/reply/", {"text": "hi"}, format="json").json()["code"] == "reconnect"
    c.refresh_from_db()
    assert c.state == "open"


def test_off_by_default(api, tenant, settings):
    settings.COMMENTS_INBOX = False
    assert api().get("/api/v1/comments/").status_code == 409
    assert api().get("/api/v1/attention/").json()["comments_open"] == 0
    with mock.patch("apps.comments.sync.sync_all") as s:
        from apps.comments.tasks import sync_comments
        sync_comments()
    s.assert_not_called()
