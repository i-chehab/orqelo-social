import pytest

pytestmark = pytest.mark.django_db
URL = "/api/v1/calendar-notes/"


def test_crud_and_range(api, tenant):
    c = api()
    r = c.post(URL, {"title": "  رمضان   ", "start_date": "2027-02-08", "end_date": "2027-03-09", "color": "green"},
               format="json")
    assert r.status_code == 201, r.json()
    assert r.json()["title"] == "رمضان"
    one = c.post(URL, {"title": "Launch", "start_date": "2027-03-15"}, format="json").json()
    assert one["end_date"] == "2027-03-15" and one["color"] == "blue"
    titles = lambda q: [n["title"] for n in c.get(URL + q).json()]  # noqa: E731
    assert titles("?from=2027-03-01&to=2027-03-31") == ["رمضان", "Launch"]
    assert titles("?from=2027-03-10&to=2027-03-14") == []
    assert titles("?from=2027-02-01&to=2027-02-08") == ["رمضان"]
    r = c.patch(f"{URL}{one['id']}/", {"end_date": "2027-03-17"}, format="json")
    assert r.status_code == 200 and r.json()["end_date"] == "2027-03-17"
    assert c.delete(f"{URL}{one['id']}/").status_code == 204
    assert api("t2").get(URL).json() == []


@pytest.mark.parametrize("body,field", [
    ({"title": " ", "start_date": "2027-01-01"}, "title"),
    ({"title": "x", "start_date": "2027-01-05", "end_date": "2027-01-01"}, "end_date"),
    ({"title": "x", "start_date": "2027-01-01", "end_date": "2027-04-01"}, "end_date"),
    ({"title": "x", "start_date": "2027-01-01", "color": "pink"}, "color"),
])
def test_validation(api, tenant, body, field):
    r = api().post(URL, body, format="json")
    assert r.status_code == 400 and field in r.json()


def test_bad_range_param(api, tenant):
    assert api().get(URL + "?from=yesterday").status_code == 400
