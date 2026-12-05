from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from tests.test_probe import jpeg, png

pytestmark = pytest.mark.django_db


def thumb(data, ctype="image/jpeg"):
    return SimpleUploadedFile("t.jpg", data, content_type=ctype)


def test_set_and_replace_thumbnail(api, tenant, video, image):
    with mock.patch("apps.posts.storage.upload_private", side_effect=lambda k, f, ct: (k, "https://cdn/" + k)) as up, \
         mock.patch("apps.posts.storage.delete") as delete:
        r = api().post(f"/api/v1/media/{video.id}/thumbnail/", {"file": thumb(jpeg(480, 854))}, format="multipart")
        assert r.status_code == 200, r.json()
        first = r.json()["thumbnail_url"]
        assert "/thumbs/" in first and first.endswith(".jpg") and up.call_args.args[2] == "image/jpeg"
        r = api().post(f"/api/v1/media/{video.id}/thumbnail/", {"file": thumb(jpeg(480, 854))}, format="multipart")
        assert r.json()["thumbnail_url"] != first
        delete.assert_called_once_with(first.removeprefix("https://cdn/"))
        # checks
        assert api().post(f"/api/v1/media/{image.id}/thumbnail/", {"file": thumb(jpeg(10, 10))}, format="multipart").status_code == 400
        assert api().post(f"/api/v1/media/{video.id}/thumbnail/", {"file": thumb(png(10, 10), "image/png")}, format="multipart").status_code == 400
        assert api().post(f"/api/v1/media/{video.id}/thumbnail/", {"file": thumb(jpeg(4000, 3000))}, format="multipart").status_code == 400
        assert api("t2").post(f"/api/v1/media/{video.id}/thumbnail/", {"file": thumb(jpeg(10, 10))}, format="multipart").status_code == 404


def test_deleting_video_deletes_thumbnail(api, tenant, video):
    video.thumbnail_key = "t1/thumbs/x.jpg"
    video.save()
    with mock.patch("apps.posts.storage.delete") as delete:
        assert api().delete(f"/api/v1/media/{video.id}/").status_code == 204
    keys = [c.args[0] for c in delete.call_args_list]
    assert video.storage_key in keys and "t1/thumbs/x.jpg" in keys
