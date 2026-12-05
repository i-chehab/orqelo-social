import csv
import io
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from apps.accounts.models import Platform, SocialAccount
from apps.accounts.oauth.common import save_account
from apps.audit.models import AuditEvent
from apps.posts.models import PostActivity
from tests.conftest import make_token

pytestmark = pytest.mark.django_db
A = AuditEvent.Action


def named(user="u1", name="Sara", perms=None):
    from rest_framework.test import APIClient
    c = APIClient()
    extra = {"user_name": name}
    if perms is not None:
        extra["perms"] = perms
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {make_token(user_id=user, **extra)}")
    return c


def test_workspace_events_are_recorded(api, tenant, ig_account, image, video):
    c = named()
    pid = c.post("/api/v1/posts/", {"caption": "Eid sale", "account_ids": [ig_account.id]},
                 format="json").json()["id"]
    assert c.delete(f"/api/v1/posts/{pid}/").status_code == 204
    with mock.patch("apps.posts.storage.delete"):
        assert c.delete(f"/api/v1/media/{video.id}/").status_code == 204
    with mock.patch("apps.accounts.lifecycle.disconnect", side_effect=lambda a: a.delete()):
        assert c.delete(f"/api/v1/accounts/{ig_account.id}/").status_code == 204

    ev = {e.action: e for e in AuditEvent.objects.all()}
    assert ev[A.POST_DELETED].detail == {"post_id": pid, "caption": "Eid sale"}
    assert ev[A.POST_DELETED].actor == "u1" and ev[A.POST_DELETED].actor_name == "Sara"
    assert ev[A.MEDIA_DELETED].detail["kind"] == "video"
    assert ev[A.ACCOUNT_DISCONNECTED].detail == {"platform": "instagram", "account": "acme"}


def test_connect_records_once_not_on_reconnect(tenant):
    state = {"tid": "t1", "uid": "u7"}
    assert save_account(state, tenant, Platform.LINKEDIN, "urn:x", {"display_name": "Me", "access_token": "a"})
    save_account(state, tenant, Platform.LINKEDIN, "urn:x", {"display_name": "Me", "access_token": "b"})
    ev = AuditEvent.objects.get()
    assert ev.action == A.ACCOUNT_CONNECTED and ev.actor == "u7"
    assert ev.detail == {"platform": "linkedin", "account": "Me"}


def test_settings_change_recorded_with_fields(tenant):
    c = named(perms=["social_studio:read", "social_studio:write", "social_studio:approve"])
    r = c.patch("/api/v1/config/", {"utm_campaign": "{platform}"}, format="json")
    assert r.status_code == 200, r.json()
    assert AuditEvent.objects.get().detail["fields"] == ["utm_campaign"]


def test_record_failure_never_breaks_caller(api, tenant, ig_account):
    pid = api().post("/api/v1/posts/", {"caption": "x", "account_ids": [ig_account.id]}, format="json").json()["id"]
    with mock.patch("apps.audit.models.AuditEvent.objects.create", side_effect=RuntimeError):
        assert api().delete(f"/api/v1/posts/{pid}/").status_code == 204


def _seed(tenant, ig_account):
    c = named()
    pid = c.post("/api/v1/posts/", {"caption": "Hello", "account_ids": [ig_account.id]}, format="json").json()["id"]
    AuditEvent.objects.create(tenant=tenant, action=A.SETTINGS_CHANGED, actor="u2", actor_name="Omar",
                              detail={"fields": ["utm_domains"]})
    return pid


def test_feed_merges_and_filters(api, tenant, ig_account):
    pid = _seed(tenant, ig_account)
    rows = api().get("/api/v1/activity/").json()["results"]
    assert [r["action"] for r in rows] == ["settings_changed", "created"]
    assert rows[1]["post_id"] == pid and rows[1]["caption_preview"] == "Hello" and rows[1]["kind"] == "post"
    assert [r["action"] for r in api().get("/api/v1/activity/?actor=u2").json()["results"]] == ["settings_changed"]
    assert [r["action"] for r in api().get("/api/v1/activity/?action=created").json()["results"]] == ["created"]
    later = (timezone.now() + timedelta(minutes=1)).isoformat()
    assert api().get("/api/v1/activity/", {"from": later}).json()["results"] == []
    assert api().get("/api/v1/activity/?from=nope").status_code == 400
    assert api("t2").get("/api/v1/activity/").json()["results"] == []


def test_feed_pages_with_before(api, tenant, ig_account, monkeypatch):
    monkeypatch.setattr("apps.audit.api.PAGE", 2)
    for i in range(3):
        AuditEvent.objects.create(tenant=tenant, action=A.REPORT_CREATED, detail={"month": f"2026-0{i + 1}"})
    first = api().get("/api/v1/activity/").json()
    assert len(first["results"]) == 2 and first["next_before"]
    second = api().get("/api/v1/activity/", {"before": first["next_before"]}).json()
    assert [r["detail"]["month"] for r in second["results"]] == ["2026-01"] and second["next_before"] is None


def test_export_csv(api, tenant, ig_account):
    _seed(tenant, ig_account)
    AuditEvent.objects.create(tenant=tenant, action=A.POST_DELETED, detail={"caption": "=HYPERLINK(1)", "post_id": 9})
    r = api().get("/api/v1/activity/export/")
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0][0].startswith("time (") and len(rows) == 4
    assert rows[1][1] == "system" and rows[1][5].startswith("'=")  # formula escaped
    assert rows[2][1] == "Omar" and "fields=['utm_domains']" in rows[2][8]
