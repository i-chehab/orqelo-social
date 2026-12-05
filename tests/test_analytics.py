from datetime import timedelta

import pytest
import responses
from django.utils import timezone

from apps.accounts.models import Platform, SocialAccount
from apps.analytics import tasks
from apps.analytics.models import PostMetric
from apps.posts.models import Post, PostMedia, PostTarget

pytestmark = pytest.mark.django_db
YT_URL = "https://www.googleapis.com/youtube/v3/videos"


@pytest.fixture
def yt(tenant):
    return SocialAccount.objects.create(
        tenant=tenant, platform=Platform.YOUTUBE, external_id="UC1", display_name="TV",
        access_token="YT", refresh_token="R", token_expires_at=timezone.now() + timedelta(hours=1),
    )


def published(tenant, account, ext_id, days_ago, fmt="reel", media=None, caption="clip"):
    post = Post.objects.create(tenant=tenant, created_by="u", format=fmt, caption=caption)
    for i, m in enumerate(media or []):
        PostMedia.objects.create(post=post, asset=m, position=i)
    return PostTarget.objects.create(
        post=post, account=account, status="published", external_post_id=ext_id,
        published_at=timezone.now() - timedelta(days=days_ago),
    )


@responses.activate
def test_youtube_day1_and_day7_snapshots(tenant, yt):
    t1 = published(tenant, yt, "VID1", 1.5)
    t7 = published(tenant, yt, "VID7", 8)
    published(tenant, yt, "TOO_NEW", 0.5)
    published(tenant, yt, "TOO_OLD", 20)
    call = responses.get(YT_URL, json={"items": [{"statistics": {
        "viewCount": "1500", "likeCount": "40", "commentCount": "7"}}]})

    assert tasks.collect_metrics() == 2
    ids = sorted(c.request.url.split("id=")[1].split("&")[0] for c in call.calls)
    assert ids == ["VID1", "VID7"]
    assert call.calls[0].request.headers["Authorization"] == "Bearer YT"
    assert PostMetric.objects.get(target=t1).kind == "d1"
    m7 = PostMetric.objects.get(target=t7)
    assert m7.kind == "d7" and m7.metrics == {"views": 1500, "likes": 40, "comments": 7}
    assert tasks.collect_metrics() == 0  # not taken twice


@responses.activate
def test_meta_skipped_unless_enabled(tenant, ig_account, image, settings):
    settings.ANALYTICS_META = False
    published(tenant, ig_account, "M1", 2, fmt="feed", media=[image])
    assert tasks.collect_metrics() == 0
    assert len(responses.calls) == 0


@responses.activate
def test_instagram_insights(tenant, ig_account, image, settings):
    settings.ANALYTICS_META = True
    t = published(tenant, ig_account, "M1", 2, fmt="feed", media=[image])
    g = f"https://graph.facebook.com/{settings.META_GRAPH_VERSION}"
    call = responses.get(f"{g}/M1/insights", json={"data": [
        {"name": "views", "total_value": {"value": 900}},
        {"name": "reach", "values": [{"value": 700}]},
        {"name": "likes", "total_value": {"value": 55}},
        {"name": "saved", "total_value": {"value": 4}},
        {"name": "unknown_metric", "total_value": {"value": 1}},
    ]})
    assert tasks.collect_metrics() == 1
    assert "metric=views%2Creach%2Clikes" in call.calls[0].request.url
    assert PostMetric.objects.get(target=t).metrics == {"views": 900, "reach": 700, "likes": 55, "saved": 4}


@responses.activate
def test_instagram_carousel_and_story_skipped(tenant, ig_account, image, settings):
    settings.ANALYTICS_META = True
    published(tenant, ig_account, "C1", 2, fmt="carousel", media=[image, image])
    published(tenant, ig_account, "S1", 2, fmt="story", media=[image])
    assert tasks.collect_metrics() == 0 and len(responses.calls) == 0


@responses.activate
def test_facebook_engagement(tenant, image, settings):
    settings.ANALYTICS_META = True
    page = SocialAccount.objects.create(tenant=tenant, platform=Platform.FACEBOOK, external_id="P",
                                        access_token="PT")
    t = published(tenant, page, "P_1", 2, fmt="feed", media=[image])
    g = f"https://graph.facebook.com/{settings.META_GRAPH_VERSION}"
    responses.get(f"{g}/P_1", json={"reactions": {"data": [], "summary": {"total_count": 31}},
                                     "comments": {"data": [], "summary": {"total_count": 5}},
                                     "shares": {"count": 2}})
    tasks.collect_metrics()
    assert PostMetric.objects.get(target=t).metrics == {"likes": 31, "comments": 5, "shares": 2}


@responses.activate
def test_errors_dont_stop_the_batch(tenant, yt):
    published(tenant, yt, "BAD", 2)
    good = published(tenant, yt, "GOOD", 2)
    responses.get(f"{YT_URL}?part=statistics&id=BAD", status=503)
    responses.get(f"{YT_URL}?part=statistics&id=GOOD",
                  json={"items": [{"statistics": {"viewCount": "3"}}]})
    assert tasks.collect_metrics() == 1
    assert PostMetric.objects.get().target == good


def test_disabled(tenant, yt, settings):
    settings.ANALYTICS_ENABLED = False
    published(tenant, yt, "V", 2)
    assert tasks.collect_metrics() == 0


def test_analytics_api_totals_and_ranking(api, tenant, yt, ig_account):
    a = published(tenant, yt, "V1", 3, caption="first")
    b = published(tenant, yt, "V2", 9, caption="second")
    c = published(tenant, ig_account, "M1", 2, fmt="feed", caption="ig")
    PostMetric.objects.create(target=a, kind="d1", metrics={"views": 100, "likes": 5})
    PostMetric.objects.create(target=b, kind="d1", metrics={"views": 50, "likes": 1})
    PostMetric.objects.create(target=b, kind="d7", metrics={"views": 400, "likes": 30, "comments": 2})
    body = api().get("/api/v1/analytics/").json()
    yt_tot = body["totals"]["youtube"]
    assert yt_tot["posts"] == 2 and yt_tot["views"] == 500 and yt_tot["likes"] == 35
    assert "shares" not in yt_tot  # YouTube didn't report shares: absent, not 0
    assert body["totals"]["instagram"] == {"posts": 1, "measured": 0, "collected": False}
    assert [r["caption_preview"] for r in body["posts"]][:2] == ["second", "first"]
    assert body["posts"][0]["snapshot"] == "d7"
    assert c.id in [r["target_id"] for r in body["posts"]]
    # other tenants see nothing
    assert api("t2").get("/api/v1/analytics/").json()["posts"] == []


def test_post_detail_includes_latest_metrics(api, tenant, yt):
    t = published(tenant, yt, "V1", 3)
    PostMetric.objects.create(target=t, kind="d1", metrics={"views": 10})
    body = api().get(f"/api/v1/posts/{t.post_id}/").json()
    assert body["targets"][0]["metrics"]["views"] == 10
    assert body["targets"][0]["metrics"]["kind"] == "d1"




def _at(tenant, account, when, likes, caption="c"):
    post = Post.objects.create(tenant=tenant, created_by="u", format="reel", caption=caption)
    t = PostTarget.objects.create(post=post, account=account, status="published",
                                  external_post_id=f"X{post.id}", published_at=when)
    if likes is not None:
        PostMetric.objects.create(target=t, kind="d7", metrics={"likes": likes})
    return t


def test_best_times_from_own_posts_in_business_tz(api, tenant, yt):
    import zoneinfo
    tenant.timezone = "Asia/Beirut"
    tenant.save()
    tz = zoneinfo.ZoneInfo("Asia/Beirut")
    base = (timezone.now() - timedelta(days=20)).astimezone(tz).replace(minute=10, second=0, microsecond=0)
    def local(day, hour):
        return (base + timedelta(days=day)).replace(hour=hour)
    # 7 measured posts: not enough to say anything yet
    for d in range(7):
        _at(tenant, yt, local(d, 9), 5)
    body = api().get("/api/v1/analytics/").json()
    assert body["best_times"] == [] and body["best_times_basis"] == 7
    assert body["timezone"] == "Asia/Beirut"
    # 19:00 local, twice, much better; a single great 22:00 post isn't ranked
    _at(tenant, yt, local(1, 19), 50)
    _at(tenant, yt, local(8, 19), 70)
    _at(tenant, yt, local(2, 22), 999)
    _at(tenant, yt, local(3, 19), None)  # unmeasured: ignored
    best = api().get("/api/v1/analytics/").json()["best_times"]
    top = best[0]
    assert top["hour"] == 19 and top["posts"] == 2 and top["avg_engagement"] == 60.0
    assert top["weekday"] == local(1, 19).weekday()
    assert all(b["hour"] != 22 for b in best)
    assert all(b["hour"] in (9, 19) for b in best)


def test_csv_export(api, tenant, yt):
    tenant.timezone = "Asia/Beirut"
    tenant.save()
    a = published(tenant, yt, "V1", 3, caption="=HYPERLINK(\"x\")\nline two")
    a.external_url = "https://youtu.be/V1"
    a.save()
    PostMetric.objects.create(target=a, kind="d7", metrics={"views": 10, "likes": 2, "comments": 1})
    published(tenant, yt, "V2", 4, caption="no numbers")
    published(tenant, yt, "OLD", 40, caption="out of range")
    r = api().get("/api/v1/analytics/export/")
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    assert "attachment" in r["Content-Disposition"]
    import csv, io
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0][0] == "published_at (Asia/Beirut)"
    assert len(rows) == 3
    first = dict(zip(rows[0], rows[1]))
    assert first["caption"].startswith("'=HYPERLINK") and "line two" in first["caption"]
    assert first["views"] == "10" and first["shares"] == "" and first["engagement"] == "3"
    assert first["url"] == "https://youtu.be/V1"
    second = dict(zip(rows[0], rows[2]))
    assert second["snapshot"] == "" and second["engagement"] == ""
    assert api("t2").get("/api/v1/analytics/export/").content.decode("utf-8-sig").count("\n") == 1


def test_comparison_uses_first_day_numbers(api, tenant, yt):
    # current period: 2 posts with d1 (likes 10, 30), one also has d7 (ignored for the comparison)
    a = published(tenant, yt, "C1", 3)
    PostMetric.objects.create(target=a, kind="d1", metrics={"likes": 10, "views": 100})
    PostMetric.objects.create(target=a, kind="d7", metrics={"likes": 999, "views": 9999})
    b = published(tenant, yt, "C2", 5)
    PostMetric.objects.create(target=b, kind="d1", metrics={"likes": 30, "views": 300})
    published(tenant, yt, "C3", 6)  # no numbers yet
    # previous 30 days: 1 post, likes 5
    c = published(tenant, yt, "P1", 40)
    PostMetric.objects.create(target=c, kind="d1", metrics={"likes": 5, "views": 50})
    published(tenant, yt, "OLD", 70)
    body = api().get("/api/v1/analytics/").json()
    cmp = body["comparison"]
    assert cmp["current"]["youtube"] == {"posts": 3, "measured": 2, "avg": {"likes": 20.0, "views": 200.0, "engagement": 20.0}}
    assert cmp["previous"]["youtube"] == {"posts": 1, "measured": 1, "avg": {"likes": 5.0, "views": 50.0, "engagement": 5.0}}
    top = body["top_by_platform"]["youtube"]
    assert [r["target_id"] for r in top] == [a.id, b.id]  # unmeasured C3 left out


def test_hashtag_stats(api, tenant, yt):
    def post(ext, days, caption, likes):
        t = published(tenant, yt, ext, days, caption=caption)
        if likes is not None:
            PostMetric.objects.create(target=t, kind="d7", metrics={"likes": likes})
    post("A", 3, "Fresh #Latte #beirut", 50)
    post("B", 5, "Another #latte day #coffee", 30)
    post("C", 6, "Only once #viral", 999)          # one use: not ranked
    post("D", 8, "#Coffee and #beirut", 10)
    post("E", 9, "#coffee no numbers yet", None)   # unmeasured: ignored
    post("F", 10, "email me a#b or &#123; html", 5)  # not hashtags
    body = api().get("/api/v1/analytics/hashtags/").json()
    assert body["basis"] == 5
    assert body["hashtags"] == [
        {"tag": "latte", "posts": 2, "avg_engagement": 40.0},
        {"tag": "beirut", "posts": 2, "avg_engagement": 30.0},
        {"tag": "coffee", "posts": 2, "avg_engagement": 20.0},
    ]
    assert api().get("/api/v1/analytics/hashtags/?platform=instagram").json()["hashtags"] == []


def test_arabic_hashtags():
    from apps.analytics.api import hashtags_of
    assert hashtags_of("قهوة #قهوة_بيروت و #Latte") == {"قهوة_بيروت", "latte"}
