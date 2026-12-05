import pytest

from apps.posts.models import MediaAsset

pytestmark = pytest.mark.django_db
URL = "/api/v1/templates/"


def test_create_use_and_missing_files(api, tenant, li_account, ig_account, image, video):
    body = {"name": " Weekly  tip ", "format": "feed", "caption": "Tip of the week: ",
            "account_ids": [li_account.id, ig_account.id], "media_ids": [video.id, image.id],
            "media_alt": {str(image.id): "Our cup"}, "target_options": {str(ig_account.id): {"first_comment": "#tips"}},
            "target_captions": {str(li_account.id): "Longer LinkedIn text"}, "repeat_weeks": 1}
    r = api().post(URL, body, format="json")
    assert r.status_code == 201, r.json()
    t = r.json()
    assert t["name"] == "Weekly tip" and [m["id"] for m in t["media"]] == [video.id, image.id]
    MediaAsset.objects.filter(id=video.id).delete()
    t = api().get(f"{URL}{t['id']}/").json()
    assert [m["id"] for m in t["media"]] == [image.id] and t["media_ids"] == [video.id, image.id]
    assert api().patch(f"{URL}{t['id']}/", {"name": "Tip"}, format="json").json()["name"] == "Tip"
    assert api("t2").get(URL).json() == []
    assert api().delete(f"{URL}{t['id']}/").status_code == 204


def test_rejects_other_tenants_ids(api, tenant, li_account, image):
    assert api("t2").post(URL, {"name": "x", "account_ids": [li_account.id]}, format="json").status_code == 400
    assert api("t2").post(URL, {"name": "x", "media_ids": [image.id]}, format="json").status_code == 400
    assert api().post(URL, {"name": "  "}, format="json").status_code == 400
