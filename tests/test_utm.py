import pytest
import responses

from apps.posts import utm
from apps.posts.models import Post, PostTarget

D = ["acme.coffee"]


@pytest.mark.parametrize("text,expected", [
    ("Menu: https://acme.coffee/menu", "Menu: https://acme.coffee/menu?utm_source=instagram&utm_medium=social&utm_campaign=social"),
    ("(see https://shop.acme.coffee/x?id=3).", "(see https://shop.acme.coffee/x?id=3&utm_source=instagram&utm_medium=social&utm_campaign=social)."),
    ("https://acme.coffee", "https://acme.coffee/?utm_source=instagram&utm_medium=social&utm_campaign=social"),
    ("https://acme.coffee/a#top", "https://acme.coffee/a?utm_source=instagram&utm_medium=social&utm_campaign=social#top"),
    ("زوروا https://acme.coffee/ar، الآن", "زوروا https://acme.coffee/ar?utm_source=instagram&utm_medium=social&utm_campaign=social، الآن"),
    ("https://acme.coffee/?utm_source=newsletter", "https://acme.coffee/?utm_source=newsletter"),
    ("https://notacme.coffee/x https://other.com/acme.coffee", "https://notacme.coffee/x https://other.com/acme.coffee"),
    ("no links here", "no links here"),
])
def test_tag_text(text, expected):
    assert utm.tag_text(text, "instagram", "social", D) == expected


def test_off_without_domains():
    assert utm.tag_text("https://acme.coffee/x", "facebook", "c", []) == "https://acme.coffee/x"


def test_clean_domains():
    assert utm.clean_domains("https://www.Acme.coffee/menu, shop.acme.coffee acme.coffee") == ["acme.coffee", "shop.acme.coffee"]
    with pytest.raises(ValueError):
        utm.clean_domains(["not a domain"])


@pytest.mark.django_db
def test_settings_api_and_per_post_campaign(api, tenant, li_account):
    r = api().patch("/api/v1/config/", {"utm_domains": ["www.acme.coffee"], "utm_campaign": "winter menu"}, format="json")
    assert r.status_code == 200 and r.json()["utm_domains"] == ["acme.coffee"]
    assert api().patch("/api/v1/config/", {"utm_domains": ["nope"]}, format="json").status_code == 400
    tenant.refresh_from_db()
    post = Post.objects.create(tenant=tenant, created_by="u", caption="Order: https://acme.coffee/order")
    t = PostTarget.objects.create(post=post, account=li_account, options={"link": "https://acme.coffee/x"})
    assert t.caption.endswith("utm_source=linkedin&utm_medium=social&utm_campaign=winter+menu")
    assert t.raw_caption == "Order: https://acme.coffee/order"
    post.utm_campaign = "launch"
    post.save()
    assert t.link == "https://acme.coffee/x?utm_source=linkedin&utm_medium=social&utm_campaign=launch"


@pytest.mark.django_db
@responses.activate
def test_facebook_publish_tags_message_and_link(tenant):
    from tests.test_facebook import PAGE, form, g, permalink, target_for
    from apps.accounts.models import Platform, SocialAccount
    from apps.publishing.adapters.facebook import FacebookPageAdapter
    page = SocialAccount.objects.create(tenant=tenant, platform=Platform.FACEBOOK, external_id=PAGE,
                                        display_name="Acme Page", access_token="PAGE-TOKEN")
    tenant.utm_domains = ["acme.coffee"]
    tenant.save()
    feed = responses.post(g(f"{PAGE}/feed"), json={"id": f"{PAGE}_1"})
    permalink(f"{PAGE}_1")
    t = target_for(tenant, page, "feed", [], caption="New: https://acme.coffee/new",
                   options={"link": "https://acme.coffee/new"})
    FacebookPageAdapter(page).publish(t)
    sent = form(feed.calls[0])
    tag = "utm_source=facebook&utm_medium=social&utm_campaign=social"
    assert sent["message"] == f"New: https://acme.coffee/new?{tag}" and sent["link"] == f"https://acme.coffee/new?{tag}"
