from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.accounts.models import Platform, SocialAccount
from apps.posts.models import MediaAsset, Post, PostTarget

from .conftest import make_token

pytestmark = pytest.mark.django_db


def future(days=3, hour=18):
    d = (timezone.now() + timedelta(days=days)).astimezone()
    return d.strftime(f"%Y-%m-%d {hour:02d}:30")


def upload(client, text, commit=False, tz="Asia/Beirut"):
    f = SimpleUploadedFile("posts.csv", text.encode("utf-8"), content_type="text/csv")
    return client.post("/api/v1/import/", {"file": f, "timezone": tz, "commit": str(commit).lower()},
                       format="multipart")


@pytest.fixture
def lib(tenant):
    return MediaAsset.objects.create(tenant=tenant, kind="image", storage_key="t1/x.jpg",
                                     original_name="winter.jpg", public_url="https://cdn/x.jpg",
                                     mime_type="image/jpeg")


def test_preview_saves_nothing_and_reports_rows(api, ig_account, li_account, lib):
    csv = (
        "scheduled_at,accounts,caption,format,media\n"
        f"{future()},acme,Winter blend,feed,winter.jpg\n"
        f"{future(4)},Ibrahim|instagram:acme,Hiring,feed,winter.jpg\n"
        f"{future(5)},nobody,x,feed,\n"
        "2020-01-01 10:00,acme,old,feed,winter.jpg\n"
        f"{future(6)},acme,reel without video,reel,winter.jpg\n"
    )
    r = upload(api(), csv)
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["committed"] is False and body["valid"] == 2 and body["invalid"] == 3
    rows = {row["row"]: row for row in body["rows"]}
    assert rows[2]["ok"] and rows[2]["accounts"] == 1
    assert rows[3]["ok"] and rows[3]["accounts"] == 2  # LinkedIn by name + Instagram by platform:name
    assert "No connected account matches 'nobody'" in rows[4]["error"]
    assert "past" in rows[5]["error"]
    assert rows[6]["error"] == "Instagram acme: Reels need a video."
    assert not Post.objects.exists()


def test_commit_creates_only_valid_rows(api, ig_account, lib):
    csv = (
        "Scheduled_At;Accounts;Caption;Media\n"  # semicolons + mixed-case headers
        f"{future()};acme;One;winter.jpg\n"
        f"{future(4)};acme;Two;missing.jpg\n"
    )
    body = upload(api(), csv, commit=True).json()
    assert body["valid"] == 1 and body["rows"][0]["post_id"]
    assert "No file named 'missing.jpg'" in body["rows"][1]["error"]
    post = Post.objects.get()
    assert post.caption == "One"
    t = PostTarget.objects.get()
    assert t.status == "scheduled"


def test_local_time_uses_given_timezone(api, ig_account, lib):
    when = (timezone.now() + timedelta(days=3)).strftime("%Y-%m-%d") + " 18:30"
    upload(api(), f"scheduled_at,accounts,media\n{when},acme,winter.jpg\n", commit=True, tz="Asia/Beirut")
    t = PostTarget.objects.get()
    from zoneinfo import ZoneInfo
    assert t.publish_at.astimezone(ZoneInfo("Asia/Beirut")).strftime("%H:%M") == "18:30"


def test_ambiguous_account_names(api, tenant, lib):
    SocialAccount.objects.create(tenant=tenant, platform=Platform.INSTAGRAM, external_id="1",
                                 display_name="Acme", access_token="t")
    SocialAccount.objects.create(tenant=tenant, platform=Platform.FACEBOOK, external_id="2",
                                 display_name="Acme", access_token="t")
    body = upload(api(), f"scheduled_at,accounts,media\n{future()},acme,winter.jpg\n"
                         f"{future(4)},facebook:Acme,winter.jpg\n").json()
    assert "several accounts" in body["rows"][0]["error"]
    assert body["rows"][1]["ok"]


def test_limits_apply_across_rows(client, ig_account, lib):
    client.defaults["HTTP_AUTHORIZATION"] = f"Bearer {make_token('t1', limits={'posts_per_month': 1})}"
    day = (timezone.now() + timedelta(days=35)).replace(day=10).strftime("%Y-%m-%d")
    csv = f"scheduled_at,accounts,media\n{day} 10:00,acme,winter.jpg\n{day} 11:00,acme,winter.jpg\n"
    body = upload(client, csv).json()
    assert body["rows"][0]["ok"] and "1 posts per month" in body["rows"][1]["error"]


def test_other_tenants_accounts_and_media_not_reachable(api, ig_account, lib):
    body = upload(api("t2"), f"scheduled_at,accounts,media\n{future()},acme,winter.jpg\n").json()
    assert "No connected account" in body["rows"][0]["error"]


def test_bad_files(api):
    assert upload(api(), "caption\nx\n").status_code == 400  # missing columns
    assert upload(api(), "").status_code == 400
    rows = "scheduled_at,accounts\n" + "".join(f"{future()},a\n" for _ in range(501))
    assert upload(api(), rows).status_code == 400


def test_csv_uses_business_timezone_by_default(client, ig_account, lib):
    client.defaults["HTTP_AUTHORIZATION"] = f"Bearer {make_token(tz='Asia/Beirut')}"
    when = (timezone.now() + timedelta(days=3)).strftime("%Y-%m-%d 18:30")
    f = SimpleUploadedFile("p.csv", f"scheduled_at,accounts,caption,format,media\n{when},acme,x,feed,winter.jpg\n".encode(),
                           content_type="text/csv")
    r = client.post("/api/v1/import/", {"file": f, "commit": "true"}, format="multipart")
    assert r.status_code == 200 and r.json()["valid"] == 1, r.json()
    post = Post.objects.get()
    from zoneinfo import ZoneInfo
    assert post.scheduled_at.astimezone(ZoneInfo("Asia/Beirut")).strftime("%H:%M") == "18:30"
