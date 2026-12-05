import io
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from apps.posts import storage
from apps.posts.models import MediaAsset, PendingUpload
from tests.test_probe import jpeg, mp4

pytestmark = pytest.mark.django_db


class FakeBucket:
    """Just enough of S3 for RangeReader and head()."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.range_calls = 0

    def get_object(self, Bucket, Key, Range=None):
        data = self.objects[Key]
        if Range:
            self.range_calls += 1
            a, b = Range.removeprefix("bytes=").split("-")
            data = data[int(a):int(b) + 1]
        return {"Body": io.BytesIO(data)}

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise KeyError(Key)
        return {"ContentLength": len(self.objects[Key])}

    def generate_presigned_url(self, op, Params, ExpiresIn):
        return f"https://bucket.test/{Params['Key']}?sig=x&len={Params['ContentLength']}"

    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)


@pytest.fixture
def bucket(settings):
    settings.S3_DIRECT_UPLOADS = True
    b = FakeBucket()
    with mock.patch.object(storage, "_client", return_value=b):
        yield b


def start(api, name, ctype, size):
    return api().post("/api/v1/media/upload-url/", {"name": name, "content_type": ctype, "size": size}, format="json")


def test_direct_upload_video_moov_at_end(api, tenant, bucket):
    data = mp4(1080, 1920, 61, moov_last=True) + b"\0" * 300_000  # moov is before the padding here
    r = start(api, "clip.mp4", "video/mp4", len(data))
    assert r.status_code == 201, r.json()
    t = r.json()
    assert t["headers"] == {"Content-Type": "video/mp4"} and f"len={len(data)}" in t["url"]
    key = PendingUpload.objects.get(id=t["upload_id"]).storage_key
    assert key.startswith(f"{tenant.external_id}/") and key.endswith(".mp4")
    bucket.objects[key] = data  # the browser's PUT
    r = api().post("/api/v1/media/complete/", {"upload_id": t["upload_id"], "tags": ["Reels"]}, format="json")
    assert r.status_code == 201, r.json()
    a = MediaAsset.objects.get(id=r.json()["id"])
    assert (a.kind, a.width, a.height, a.duration_seconds, a.size_bytes, a.tags) == ("video", 1080, 1920, 61, len(data), ["reels"])
    assert a.original_name == "clip.mp4" and not PendingUpload.objects.exists()
    assert bucket.range_calls <= 4  # read a few chunks, not the file


@pytest.mark.parametrize("announced,actual,ctype,msg", [
    (1000, jpeg(100, 100), "image/jpeg", "size announced"),
    (None, b"<html>not an image</html>", "image/jpeg", "isn't a JPEG"),
    (None, jpeg(100, 100), "image/png", "isn't a JPEG"),  # announced PNG, sent JPEG
])
def test_bad_uploads_are_deleted(api, tenant, bucket, announced, actual, ctype, msg):
    r = start(api, "x", ctype, announced or len(actual))
    t = r.json()
    key = PendingUpload.objects.get(id=t["upload_id"]).storage_key
    bucket.objects[key] = actual
    r = api().post("/api/v1/media/complete/", {"upload_id": t["upload_id"]}, format="json")
    assert r.status_code == 400 and msg in str(r.json())
    assert key not in bucket.objects and not PendingUpload.objects.exists() and not MediaAsset.objects.exists()


def test_start_checks_and_ownership(api, tenant, bucket, settings):
    assert start(api, "x", "image/gif", 10).status_code == 400
    assert start(api, "x", "image/jpeg", storage.MAX_BYTES["image"] + 1).status_code == 400
    t = start(api, "x", "image/jpeg", 10).json()
    assert api().post("/api/v1/media/complete/", {"upload_id": t["upload_id"]}, format="json").json()["code"] == "missing"
    assert api("t2").post("/api/v1/media/complete/", {"upload_id": t["upload_id"]}, format="json").status_code == 404
    settings.S3_DIRECT_UPLOADS = False
    assert start(api, "x", "image/jpeg", 10).json()["code"] == "direct_uploads_off"


def test_expired_pending_cleaned(tenant, bucket):
    from apps.publishing.tasks import cleanup_orphan_media
    bucket.objects["k1"] = b"x"
    PendingUpload.objects.create(tenant=tenant, storage_key="k1", content_type="image/jpeg", size_bytes=1,
                                 expires_at=timezone.now() - timedelta(minutes=1))
    PendingUpload.objects.create(tenant=tenant, storage_key="k2", content_type="image/jpeg", size_bytes=1,
                                 expires_at=timezone.now() + timedelta(minutes=30))
    cleanup_orphan_media()
    assert "k1" not in bucket.objects and list(PendingUpload.objects.values_list("storage_key", flat=True)) == ["k2"]
