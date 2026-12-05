import pytest
from django.utils import timezone

from apps.bio.models import BioClick, BioPage
from apps.posts.models import MediaAsset, Post, PostMedia, PostTarget

pytestmark = pytest.mark.django_db
URL = "/api/v1/bio/"


def setup_page(api, **extra):
    body = {"enabled": True, "slug": "Acme-Coffee", "title": "Acme Coffee", "bio": "Beirut ☕", "language": "ar",
            "links": [{"title": "Menu", "url": "https://acme.coffee/menu"}, {"title": "WhatsApp", "url": "https://wa.me/9611"}],
            **extra}
    r = api().put(URL, body, format="json")
    assert r.status_code == 200, r.json()
    return r.json()


def test_settings_roundtrip(api, tenant):
    assert api().get(URL).json()["slug"] == ""
    page = setup_page(api)
    assert page["slug"] == "acme-coffee" and page["public_url"].endswith("/l/acme-coffee/")
    ids = [x["id"] for x in page["links"]]
    assert all(ids) and len(set(ids)) == 2
    # ids stay when links are reordered, so clicks follow them
    again = api().put(URL, {**page, "links": list(reversed(page["links"]))}, format="json").json()
    assert [x["id"] for x in again["links"]] == list(reversed(ids))


@pytest.mark.parametrize("patch,field", [
    ({"slug": "ab"}, "slug"), ({"slug": "api"}, "slug"), ({"slug": "has space"}, "slug"),
    ({"links": [{"title": "x", "url": "javascript:alert(1)"}]}, "links"),
    ({"language": "fr"}, "language"),
])
def test_validation(api, tenant, patch, field):
    body = {"enabled": True, "slug": "acme", "title": "A", **patch}
    r = api().put(URL, body, format="json")
    assert r.status_code == 400 and field in r.json()


def test_slug_unique_across_tenants(api, tenant):
    setup_page(api)
    r = api("t2").put(URL, {"enabled": True, "slug": "acme-coffee", "title": "Other"}, format="json")
    assert r.status_code == 400 and "taken" in str(r.json())


def test_public_page_and_clicks(api, client, tenant, ig_account):
    tenant.utm_domains = ["acme.coffee"]
    tenant.save()
    page = setup_page(api)
    img = MediaAsset.objects.create(tenant=tenant, kind="image", storage_key="k", public_url="https://cdn/p.jpg",
                                    mime_type="image/jpeg")
    post = Post.objects.create(tenant=tenant, created_by="u", caption="New latte")
    PostMedia.objects.create(post=post, asset=img, position=0)
    t = PostTarget.objects.create(post=post, account=ig_account, status="published", external_post_id="M1",
                                  external_url="https://instagram.com/p/M1", published_at=timezone.now())
    r = client.get("/l/acme-coffee/")
    html = r.content.decode()
    assert r.status_code == 200 and 'dir="rtl"' in html and "Menu" in html and "https://cdn/p.jpg" in html
    assert "آخر المنشورات" in html
    menu_id = page["links"][0]["id"]
    r = client.get(f"/l/acme-coffee/go/{menu_id}")
    assert r.status_code == 302
    assert r["Location"] == "https://acme.coffee/menu?utm_source=linkinbio&utm_medium=social&utm_campaign=social"
    client.get(f"/l/acme-coffee/go/{menu_id}")
    assert client.get(f"/l/acme-coffee/go/post:{t.id}")["Location"] == "https://instagram.com/p/M1"
    assert BioClick.objects.get(link_id=menu_id).count == 2
    assert api().get(URL).json()["clicks"] == {menu_id: 2, f"post:{t.id}": 1}


def test_public_page_closed_cases(api, client, tenant, li_account):
    setup_page(api)
    assert client.get("/l/acme-coffee/go/nope").status_code == 404           # not a saved link
    assert client.get("/l/acme-coffee/go/post:999999").status_code == 404    # not our post
    assert client.post("/l/acme-coffee/").status_code == 405
    BioPage.objects.update(enabled=False)
    assert client.get("/l/acme-coffee/").status_code == 404
    BioPage.objects.update(enabled=True)
    tenant.is_active = False
    tenant.save()
    assert client.get("/l/acme-coffee/").status_code == 404
