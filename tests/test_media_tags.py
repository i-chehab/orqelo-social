import pytest

from apps.posts.media_tags import normalize
from apps.posts.models import MediaAsset

pytestmark = pytest.mark.django_db


def asset(tenant, name, tags=(), kind="image"):
    return MediaAsset.objects.create(tenant=tenant, kind=kind, storage_key=name, public_url=f"https://cdn/{name}",
                                     mime_type="image/jpeg", original_name=name, tags=list(tags))


def test_normalize():
    assert normalize(["  Menu ", "menu", "رمضان  2027", ""]) == ["menu", "رمضان 2027"]
    assert normalize("a, B ,a") == ["a", "b"]
    with pytest.raises(ValueError):
        normalize([str(i) for i in range(21)])
    assert len(normalize(["x" * 80])[0]) == 40


def test_patch_rename_and_tag(api, tenant):
    a = asset(tenant, "IMG_001.jpg")
    r = api().patch(f"/api/v1/media/{a.id}/", {"original_name": "Latte art", "tags": ["Menu", " Drinks "]}, format="json")
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["original_name"] == "Latte art" and body["tags"] == ["menu", "drinks"] and body["used_in"] == 0
    assert "public_url" in body
    assert api("t2").patch(f"/api/v1/media/{a.id}/", {"tags": ["x"]}, format="json").status_code == 404
    assert api().put(f"/api/v1/media/{a.id}/", {"tags": ["x"]}, format="json").status_code == 405


def test_filter_search_and_tag_list(api, tenant):
    asset(tenant, "latte.jpg", ["menu", "drinks"])
    asset(tenant, "croissant.jpg", ["menu", "food"])
    asset(tenant, "team.jpg", ["رمضان"])
    def names(r):
        return sorted(x["original_name"] for x in r.json()["results"])
    assert names(api().get("/api/v1/media/?tag=menu")) == ["croissant.jpg", "latte.jpg"]
    assert names(api().get("/api/v1/media/?tag=menu&tag=food")) == ["croissant.jpg"]
    assert names(api().get("/api/v1/media/?q=LATTE")) == ["latte.jpg"]
    assert names(api().get("/api/v1/media/?q=رمضان")) == ["team.jpg"]
    assert names(api().get("/api/v1/media/?q=Drinks")) == ["latte.jpg"]
    r = api().get("/api/v1/media/tags/")
    assert r.json()[0] == {"tag": "menu", "count": 2} and {"tag": "رمضان", "count": 1} in r.json()
    assert api("t2").get("/api/v1/media/tags/").json() == []


def test_bulk_tag(api, tenant):
    a, b = asset(tenant, "a.jpg", ["old"]), asset(tenant, "b.jpg")
    r = api().post("/api/v1/media/bulk-tag/", {"ids": [a.id, b.id], "add": ["Summer"], "remove": ["old"]}, format="json")
    assert r.status_code == 200 and r.json() == {"updated": 2}
    a.refresh_from_db()
    b.refresh_from_db()
    assert a.tags == ["summer"] and b.tags == ["summer"]
    assert api().post("/api/v1/media/bulk-tag/", {"ids": [a.id], "add": ["summer"]}, format="json").json() == {"updated": 0}
    assert api().post("/api/v1/media/bulk-tag/", {"ids": [], "add": ["x"]}, format="json").status_code == 400
    # another tenant's file is not touched
    assert api("t2").post("/api/v1/media/bulk-tag/", {"ids": [a.id], "add": ["x"]}, format="json").json() == {"updated": 0}


def test_upload_with_tags(api, tenant):
    from unittest import mock

    from django.core.files.uploadedfile import SimpleUploadedFile

    from tests.test_probe import jpeg
    f = SimpleUploadedFile("a.jpg", jpeg(100, 100), content_type="image/jpeg")
    with mock.patch("apps.posts.storage.upload", return_value=("k", "https://cdn/k")):
        r = api().post("/api/v1/media/", {"file": f, "tags": ["Menu", "menu"]}, format="multipart")
    assert r.status_code == 201, r.json()
    assert r.json()["tags"] == ["menu"]
