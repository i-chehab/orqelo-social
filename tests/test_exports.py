import csv
import io
import json
import zipfile
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.analytics.models import PostMetric
from apps.audit.models import AuditEvent
from apps.exports import build as build_mod
from apps.exports.models import WorkspaceExport
from apps.exports.tasks import build_export, expire_exports
from apps.posts.models import Post, PostMedia, PostTarget

from .conftest import make_token

pytestmark = pytest.mark.django_db
APPROVER = ["social_studio:read", "social_studio:write", "social_studio:approve"]


class FakeS3:
    """Just enough of boto3's S3 client for exports."""

    def __init__(self, objects=None):
        self.objects = dict(objects or {})
        self.uploads: dict[str, dict] = {}
        self.part_sizes: list[int] = []

    def create_multipart_upload(self, Bucket, Key, ContentType):
        self.uploads[Key] = {}
        return {"UploadId": "U-" + Key}

    def upload_part(self, Bucket, Key, UploadId, PartNumber, Body):
        self.uploads[Key][PartNumber] = Body
        self.part_sizes.append(len(Body))
        return {"ETag": f"e{PartNumber}"}

    def complete_multipart_upload(self, Bucket, Key, UploadId, MultipartUpload):
        parts = self.uploads.pop(Key)
        self.objects[Key] = b"".join(parts[p["PartNumber"]] for p in MultipartUpload["Parts"])

    def abort_multipart_upload(self, Bucket, Key, UploadId):
        self.uploads.pop(Key, None)

    def get_object(self, Bucket, Key, Range=None):
        if Key not in self.objects:
            raise KeyError(Key)
        return {"Body": io.BytesIO(self.objects[Key])}

    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)

    def generate_presigned_url(self, op, Params, ExpiresIn):
        return f"https://bucket.example.com/{Params['Key']}?sig=1"


@pytest.fixture
def s3():
    fake = FakeS3({"t1/a.jpg": b"\xff\xd8JPEGDATA", "t1/v.mp4": b"MP4" * 1000})
    with mock.patch("apps.posts.storage._client", return_value=fake):
        yield fake


def client(perms=APPROVER):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {make_token(perms=perms, user_name='Sara')}")
    return c


def seed(tenant, ig_account, image):
    post = Post.objects.create(tenant=tenant, created_by="u1", caption="عرض العيد =1+1", format="feed")
    PostMedia.objects.create(post=post, asset=image, position=0, alt_text="a cup")
    t = PostTarget.objects.create(post=post, account=ig_account, status="published",
                                  published_at=timezone.now(), external_url="https://instagram.com/p/x")
    PostMetric.objects.create(target=t, kind="d1", metrics={"likes": 9})
    AuditEvent.objects.create(tenant=tenant, action="settings_changed", actor="u1", detail={"fields": ["utm"]})
    return post


def test_export_end_to_end(tenant, ig_account, image, video, s3, monkeypatch, django_capture_on_commit_callbacks):
    monkeypatch.setattr(build_mod, "PART", 6 * 1024 * 1024)
    post = seed(tenant, ig_account, image)
    with mock.patch("apps.exports.tasks.build_export.delay") as delay:
        with django_capture_on_commit_callbacks(execute=True):
            r = client().post("/api/v1/exports/", {}, format="json")
        assert r.status_code == 201 and r.json()["status"] == "pending"
        eid = r.json()["id"]
        delay.assert_called_once_with(eid)
        # A second request while one is pending returns it.
        again = client().post("/api/v1/exports/", {}, format="json")
        assert again.status_code == 409 and again.json()["id"] == eid
    assert build_export(eid) == "ready"
    assert build_export(eid) == "skipped"  # delivered twice: built once
    e = WorkspaceExport.objects.get(id=eid)
    assert e.status == "ready" and e.expires_at > timezone.now() + timedelta(days=6)
    data = s3.objects[e.storage_key]
    assert e.size_bytes == len(data) and e.storage_key.startswith("t1/exports/")

    z = zipfile.ZipFile(io.BytesIO(data))
    names = set(z.namelist())
    assert {"README.txt", "workspace.json", "accounts.csv", "posts.json", "posts.csv", "activity.csv",
            "media.csv"} <= names
    assert z.read(f"media/{image.id}-a.jpg") == b"\xff\xd8JPEGDATA"
    assert z.read(f"media/{video.id}-v.mp4") == b"MP4" * 1000
    posts = json.loads(z.read("posts.json"))
    assert posts[0]["caption"] == "عرض العيد =1+1" and posts[0]["accounts"][0]["metrics"]["likes"] == 9
    assert posts[0]["media"][0]["alt_text"] == "a cup"
    rows = list(csv.reader(io.StringIO(z.read("posts.csv").decode("utf-8-sig"))))
    assert rows[1][2].startswith("'=") or rows[1][2] == "عرض العيد =1+1"
    accounts = z.read("accounts.csv").decode("utf-8-sig")
    assert "IG-TOKEN" not in accounts and "acme" in accounts
    assert "settings_changed" in z.read("activity.csv").decode("utf-8-sig")
    assert AuditEvent.objects.filter(action="export_started").count() == 1

    r = client().get(f"/api/v1/exports/{eid}/file/")
    assert r.status_code == 200 and e.storage_key in r.json()["url"]
    assert client().get("/api/v1/exports/").json()[0]["id"] == eid


def test_without_media_and_missing_files(tenant, ig_account, image, s3):
    s3.objects.pop("t1/a.jpg")
    e = WorkspaceExport.objects.create(tenant=tenant, include_media=False)
    build_export(e.id)
    e.refresh_from_db()
    z = zipfile.ZipFile(io.BytesIO(s3.objects[e.storage_key]))
    assert not [n for n in z.namelist() if n.startswith("media/")]
    e2 = WorkspaceExport.objects.create(tenant=tenant, include_media=True)
    build_export(e2.id)
    e2.refresh_from_db()
    z2 = zipfile.ZipFile(io.BytesIO(s3.objects[e2.storage_key]))
    assert f"media/{image.id}-a.jpg.missing.txt" in z2.namelist()


def test_failure_aborts_upload(tenant, s3):
    e = WorkspaceExport.objects.create(tenant=tenant)
    with mock.patch("apps.exports.build.posts_data", side_effect=RuntimeError("boom")):
        assert build_export(e.id) == "failed"
    e.refresh_from_db()
    assert e.status == "failed" and "boom" in e.error and not s3.uploads


def test_expire(tenant, s3):
    e = WorkspaceExport.objects.create(tenant=tenant, status="ready", storage_key="t1/exports/x.zip",
                                       expires_at=timezone.now() - timedelta(minutes=1))
    s3.objects["t1/exports/x.zip"] = b"zip"
    assert expire_exports() == 1
    e.refresh_from_db()
    assert e.status == "expired" and "t1/exports/x.zip" not in s3.objects
    assert client().get(f"/api/v1/exports/{e.id}/file/").status_code == 404


def test_only_approvers_and_own_tenant(tenant, s3):
    r = client(["social_studio:read", "social_studio:write"]).post("/api/v1/exports/", {}, format="json")
    assert r.status_code == 403
    e = WorkspaceExport.objects.create(tenant=tenant, status="ready", storage_key="k")
    other = APIClient()
    other.credentials(HTTP_AUTHORIZATION=f"Bearer {make_token('t2', perms=APPROVER)}")
    assert other.get(f"/api/v1/exports/{e.id}/file/").status_code == 404


def test_internal_api(tenant, s3, settings):
    settings.ORQELO_INTERNAL_KEY = "ik"
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION="Bearer ik")
    with mock.patch("apps.exports.tasks.build_export.delay"):
        r = c.post("/api/internal/tenants/t1/export/", {"include_media": False}, format="json")
    assert r.status_code == 202 and r.json()["status"] == "pending" and r.json()["download_url"] is None
    eid = r.json()["id"]
    build_export(eid)
    r = c.get(f"/api/internal/tenants/t1/export/{eid}/")
    assert r.json()["status"] == "ready" and r.json()["download_url"].startswith("https://bucket.example.com/t1/exports/")
    assert c.get(f"/api/internal/tenants/t2/export/{eid}/").status_code == 404
    assert c.post("/api/internal/tenants/nope/export/").status_code == 404


def test_multipart_writer_splits_parts(s3, monkeypatch):
    monkeypatch.setattr(build_mod, "PART", 10)
    w = build_mod.MultipartWriter("t1/exports/p.zip", "application/zip")
    w.write(b"a" * 7)
    w.write(b"b" * 18)
    w.finish()
    assert s3.part_sizes == [10, 10, 5] and s3.objects["t1/exports/p.zip"] == b"a" * 7 + b"b" * 18
