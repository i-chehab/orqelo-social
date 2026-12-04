"""List endpoints must not run a query per row (N+1). Each check loads the
endpoint with a few rows, then with three times as many, and expects the same
number of queries."""
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Platform, SocialAccount
from apps.analytics.models import PostMetric
from apps.posts import activity
from apps.posts.models import MediaAsset, Post, PostMedia, PostTarget, Snippet

pytestmark = pytest.mark.django_db


@pytest.fixture
def accounts(tenant):
    return [
        SocialAccount.objects.create(tenant=tenant, platform=Platform.INSTAGRAM, external_id="ig",
                                     display_name="IG", access_token="x"),
        SocialAccount.objects.create(tenant=tenant, platform=Platform.YOUTUBE, external_id="yt",
                                     display_name="YT", access_token="x"),
    ]


def add_posts(tenant, accounts, n, start=0):
    now = timezone.now()
    for i in range(start, start + n):
        post = Post.objects.create(tenant=tenant, created_by="u", caption=f"p{i}",
                                   scheduled_at=now - timedelta(days=1, minutes=i))
        for j in range(2):
            m = MediaAsset.objects.create(tenant=tenant, kind="image", storage_key=f"k{i}{j}",
                                          public_url=f"https://cdn/{i}{j}.jpg", mime_type="image/jpeg")
            PostMedia.objects.create(post=post, asset=m, position=j, alt_text="a")
        for k, acc in enumerate(accounts):
            failed = k == 1 and i % 2 == 0
            t = PostTarget.objects.create(
                post=post, account=acc, status="failed" if failed else "published",
                publish_at=post.scheduled_at, published_at=None if failed else now - timedelta(hours=i + 1),
                last_error="boom" if failed else "", external_url="https://x/y",
            )
            if not failed:
                PostMetric.objects.create(target=t, kind="d7", metrics={"likes": i})
        activity.record(post, "created")
        Snippet.objects.create(tenant=tenant, kind="hashtags", name=f"s{i}", text="#a")


def count(client, url, **params):
    with CaptureQueriesContext(connection) as ctx:
        r = client.get(url, params)
    assert r.status_code == 200, (url, r.status_code)
    return len(ctx.captured_queries)


URLS = [
    ("/api/v1/posts/", {}),
    ("/api/v1/posts/", {"q": "p"}),
    ("/api/v1/media/", {}),
    ("/api/v1/accounts/", {}),
    ("/api/v1/snippets/", {}),
    ("/api/v1/attention/", {}),
    ("/api/v1/analytics/", {}),
    ("/api/v1/analytics/export/", {}),
]


@pytest.mark.parametrize("url,params", URLS)
def test_no_query_per_row(api, tenant, accounts, url, params):
    c = api()
    add_posts(tenant, accounts, 3)
    few = count(c, url, **params)
    add_posts(tenant, accounts, 6, start=3)
    many = count(c, url, **params)
    assert many == few, f"{url}: {few} queries with 3 posts, {many} with 9"


def test_post_detail_query_budget(api, tenant, accounts):
    add_posts(tenant, accounts, 1)
    pid = Post.objects.get().id
    assert count(api(), f"/api/v1/posts/{pid}/") <= 12
    assert count(api(), f"/api/v1/posts/{pid}/activity/") <= 8
