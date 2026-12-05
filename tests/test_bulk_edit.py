from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Platform, SocialAccount
from apps.posts.models import Post, PostActivity, PostTarget

pytestmark = pytest.mark.django_db
URL = "/api/v1/posts/bulk-edit/"


def at(h):
    return (timezone.now() + timedelta(hours=h)).replace(second=0, microsecond=0)


def make(api, accounts, caption="Fresh bread", when=None, captions=None):
    body = {"caption": caption, "account_ids": [a.id for a in accounts]}
    if when:
        body["scheduled_at"] = when.isoformat()
    if captions:
        body["target_captions"] = captions
    r = api().post("/api/v1/posts/", body, format="json")
    assert r.status_code == 201, r.json()
    return r.json()["id"]


def test_shift_time(api, li_account):
    a, b = make(api, [li_account], when=at(5)), make(api, [li_account], when=at(30))
    d = make(api, [li_account])  # draft
    r = api().post(URL, {"ids": [a, b, d], "shift_minutes": 24 * 60}, format="json").json()
    assert r["done"] == [a, b] and "draft" in r["skipped"][str(d)]
    assert Post.objects.get(id=a).scheduled_at == at(5) + timedelta(days=1)
    t = PostTarget.objects.get(post_id=a)
    assert t.publish_at == at(5) + timedelta(days=1) and t.status == "scheduled"
    assert PostActivity.objects.filter(post_id=a, action="edited").exists()


def test_shift_into_the_past_is_skipped(api, li_account):
    a = make(api, [li_account], when=at(2))
    r = api().post(URL, {"ids": [a], "shift_minutes": -5 * 60}, format="json").json()
    assert r["done"] == [] and "past" in r["skipped"][str(a)]
    assert Post.objects.get(id=a).scheduled_at == at(2)


def test_add_text_also_to_custom_captions(api, li_account, tenant):
    fb = SocialAccount.objects.create(tenant=tenant, platform=Platform.FACEBOOK, external_id="p1",
                                      display_name="Page", access_token="t")
    a = make(api, [li_account, fb], when=at(3), captions={str(fb.id): "Page version"})
    r = api().post(URL, {"ids": [a, a], "add_text": "#EidSale"}, format="json").json()
    assert r["done"] == [a]
    post = Post.objects.get(id=a)
    assert post.caption == "Fresh bread\n\n#EidSale"
    assert PostTarget.objects.get(post=post, account=fb).caption_override == "Page version\n\n#EidSale"
    again = api().post(URL, {"ids": [a], "add_text": "#EidSale"}, format="json").json()
    assert "Already" in again["skipped"][str(a)]
    # With another change, the text part is just left out.
    both = api().post(URL, {"ids": [a], "add_text": "#EidSale", "shift_minutes": 60}, format="json").json()
    assert both["done"] == [a] and Post.objects.get(id=a).caption == "Fresh bread\n\n#EidSale"


def test_accounts_add_remove(api, li_account, ig_account, image):
    a = make(api, [li_account], when=at(3))
    r = api().post(URL, {"ids": [a], "remove_account_ids": [li_account.id]}, format="json").json()
    assert "no accounts" in r["skipped"][str(a)]
    # Instagram needs media: the post's own checks still apply.
    r = api().post(URL, {"ids": [a], "add_account_ids": [ig_account.id]}, format="json").json()
    assert r["done"] == [] and r["skipped"][str(a)]
    assert list(PostTarget.objects.filter(post_id=a).values_list("account_id", flat=True)) == [li_account.id]


def test_dry_run_changes_nothing(api, li_account):
    a = make(api, [li_account], when=at(5))
    r = api().post(URL, {"ids": [a], "shift_minutes": 60, "dry_run": True}, format="json").json()
    assert r == {"done": [a], "skipped": {}, "dry_run": True}
    assert Post.objects.get(id=a).scheduled_at == at(5)
    assert not PostActivity.objects.filter(post_id=a, action="edited").exists()


def test_validation_and_tenancy(api, li_account):
    a = make(api, [li_account], when=at(5))
    assert api().post(URL, {"ids": [a]}, format="json").status_code == 400
    assert api().post(URL, {"ids": [], "shift_minutes": 5}, format="json").status_code == 400
    assert api().post(URL, {"ids": [a], "shift_minutes": True}, format="json").status_code == 400
    r = api("t2").post(URL, {"ids": [a], "shift_minutes": 60}, format="json").json()
    assert r["skipped"] == {str(a): "Not found."}


def test_published_posts_are_skipped(api, li_account):
    a = make(api, [li_account], when=at(5))
    PostTarget.objects.filter(post_id=a).update(status="published")
    r = api().post(URL, {"ids": [a], "add_text": "x"}, format="json").json()
    assert "published" in r["skipped"][str(a)]
