from datetime import date, datetime, timedelta
from unittest import mock
import zoneinfo

import pytest
from django.utils import timezone

from apps.analytics import reports
from apps.analytics.models import PostMetric, Report
from apps.posts.models import Post, PostTarget

pytestmark = pytest.mark.django_db
BEIRUT = zoneinfo.ZoneInfo("Asia/Beirut")


def published(tenant, account, when, caption, likes=None, d1=None):
    post = Post.objects.create(tenant=tenant, created_by="u", caption=caption)
    t = PostTarget.objects.create(post=post, account=account, status="published", external_post_id=f"x{post.id}",
                                  published_at=when)
    if likes is not None:
        PostMetric.objects.create(target=t, kind="d7", metrics={"likes": likes, "views": likes * 10})
    if d1 is not None:
        PostMetric.objects.create(target=t, kind="d1", metrics={"likes": d1})
    return t


@pytest.fixture
def data(tenant, ig_account):
    tenant.timezone = "Asia/Beirut"
    tenant.name = "Acme Coffee"
    tenant.save()
    published(tenant, ig_account, datetime(2026, 11, 3, 10, tzinfo=BEIRUT), "Latte art #latte", 40, d1=20)
    published(tenant, ig_account, datetime(2026, 11, 20, 18, tzinfo=BEIRUT), "قهوة الصباح #latte", 60, d1=30)
    # 1 Nov 00:30 Beirut is still 31 Oct in UTC: must count for November
    published(tenant, ig_account, datetime(2026, 11, 1, 0, 30, tzinfo=BEIRUT), "Midnight post", 5, d1=5)
    published(tenant, ig_account, datetime(2026, 10, 15, 10, tzinfo=BEIRUT), "October", 10, d1=10)
    published(tenant, ig_account, datetime(2026, 12, 1, 0, 30, tzinfo=BEIRUT), "December", 99)
    return tenant


def test_context_uses_business_month(data):
    ctx = reports.build_context(data, date(2026, 11, 1), "en")
    assert ctx["total_posts"] == 3 and ctx["month_label"] == "November 2026"
    assert [r["caption_preview"] for r in ctx["top"]] == ["قهوة الصباح #latte", "Latte art #latte", "Midnight post"]
    cmp = ctx["comparison"][0]
    assert cmp["posts"] == 3 and cmp["posts_before"] == 1 and cmp["eng"] == 18.3 and cmp["eng_before"] == 10.0
    assert cmp["pct"] == 83
    assert ctx["hashtags"][0]["tag"] == "latte"
    ar = reports.build_context(data, date(2026, 11, 1), "ar")
    assert ar["month_label"] == "تشرين الثاني 2026" and ar["rtl"] and "Asia/Beirut" in ar["t"]["times_tz"]


def test_pdf_renders_in_both_languages(data):
    for lang in ("en", "ar"):
        pdf = reports.render_pdf(reports.build_context(data, date(2026, 11, 1), lang))
        assert pdf[:5] == b"%PDF-" and len(pdf) > 5000


def test_api_create_list_download_delete(api, data):
    stored = {}

    def upload(key, f, ct):
        stored[key] = f.read()
        return key, "https://cdn/" + key

    class Body:
        def __init__(self, b):
            self.b = b

        def iter_chunks(self, n):
            yield self.b

    with mock.patch("apps.posts.storage.upload_private", side_effect=upload), \
         mock.patch("apps.posts.storage.open_stream", side_effect=lambda k: Body(stored[k])), \
         mock.patch("apps.posts.storage.delete") as delete:
        r = api().post("/api/v1/reports/", {"month": "2026-11", "language": "ar"}, format="json")
        assert r.status_code == 201, r.json()
        rid = r.json()["id"]
        key = Report.objects.get(id=rid).storage_key
        assert key.startswith(f"{data.external_id}/reports/2026-11-") and len(key.split("-")[-1]) == 36  # uuid hex + .pdf
        assert [x["id"] for x in api().get("/api/v1/reports/").json()] == [rid]
        d = api().get(f"/api/v1/reports/{rid}/")
        assert d.status_code == 200 and d["Content-Type"] == "application/pdf"
        assert b"".join(d.streaming_content)[:5] == b"%PDF-"
        assert api("t2").get(f"/api/v1/reports/{rid}/").status_code == 404
        assert api().delete(f"/api/v1/reports/{rid}/").status_code == 204
        delete.assert_called_once_with(key)
    assert api().post("/api/v1/reports/", {"month": "2099-01"}, format="json").status_code == 400
    assert api().post("/api/v1/reports/", {"month": "nov"}, format="json").status_code == 400


def test_monthly_task(data, settings):
    from apps.analytics.tasks import monthly_reports
    data.monthly_report_language = "en"
    data.save()
    first = datetime(2026, 12, 1, 9, tzinfo=BEIRUT)
    with mock.patch("django.utils.timezone.now", return_value=first), \
         mock.patch("apps.posts.storage.upload_private", return_value=("k", "u")):
        assert monthly_reports() == 1
        assert monthly_reports() == 0  # once per month
    rep = Report.objects.get()
    assert rep.month == date(2026, 11, 1) and rep.created_by == ""
    with mock.patch("django.utils.timezone.now", return_value=first + timedelta(days=1)):
        assert monthly_reports() == 0  # only on the 1st
