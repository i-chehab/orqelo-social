import pytest

from apps.posts import api as posts_api
from apps.posts.models import Snippet

pytestmark = pytest.mark.django_db
URL = "/api/v1/snippets/"


def test_crud_and_filter(api):
    c = api()
    r = c.post(URL, {"kind": "hashtags", "name": "Coffee", "text": "#coffee #beirut"}, format="json")
    assert r.status_code == 201 and r.json()["created_by"] == "u1"
    c.post(URL, {"kind": "caption", "name": " Weekend ", "text": "Open till midnight"}, format="json")
    assert [s["name"] for s in c.get(URL).json()] == ["Weekend", "Coffee"]  # captions first
    assert [s["name"] for s in c.get(URL + "?kind=hashtags").json()] == ["Coffee"]
    sid = Snippet.objects.get(name="Coffee").id
    assert c.patch(f"{URL}{sid}/", {"text": "#coffee #saida"}, format="json").json()["text"] == "#coffee #saida"
    assert c.delete(f"{URL}{sid}/").status_code == 204


@pytest.mark.parametrize("body,field", [
    ({"kind": "hashtags", "name": "x", "text": "coffee #beirut"}, "text"),
    ({"kind": "hashtags", "name": "x", "text": "# #a"}, "text"),
    ({"kind": "caption", "name": "  ", "text": "hi"}, "name"),
    ({"kind": "caption", "name": "x", "text": "   "}, "text"),
    ({"kind": "other", "name": "x", "text": "hi"}, "kind"),
])
def test_validation(api, body, field):
    r = api().post(URL, body, format="json")
    assert r.status_code == 400 and field in r.json()


def test_tenant_isolation_and_cap(api, monkeypatch):
    api().post(URL, {"kind": "caption", "name": "mine", "text": "t"}, format="json")
    assert api("t2").get(URL).json() == []
    sid = Snippet.objects.get().id
    assert api("t2").delete(f"{URL}{sid}/").status_code == 404
    monkeypatch.setattr(posts_api, "MAX_SNIPPETS", 1)
    r = api().post(URL, {"kind": "caption", "name": "two", "text": "t"}, format="json")
    assert r.status_code == 400 and "up to 1" in r.json()["detail"]
