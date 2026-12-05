import re
from datetime import timedelta
from unittest import mock
from urllib.parse import parse_qs, urlparse

import pytest
import responses
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from apps.identity import messaging
from apps.identity.models import Membership, OneTimeCode, RefreshToken, User
from apps.tenants.models import Tenant

pytestmark = pytest.mark.django_db
PW = "correct horse battery 9"


@pytest.fixture(autouse=True)
def sync_tasks(settings, django_capture_on_commit_callbacks):
    """Run email/SMS tasks inline and capture what's sent."""
    sent = {"phone": []}
    settings.STUDIO_APP_URL = "https://app.example.com"
    with mock.patch.object(messaging.deliver_email, "delay", side_effect=lambda *a: messaging.deliver_email(*a)), \
         mock.patch.object(messaging.deliver_phone_code, "delay",
                           side_effect=lambda phone, code, loc: sent["phone"].append((phone, code, loc))):
        yield sent


def c():
    cl = APIClient()
    cl.defaults["HTTP_X_REQUESTED_WITH"] = "fetch"
    return cl


def bearer(cl, access):
    cl.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    return cl


def link_from_mail(i=-1) -> str:
    return re.search(r"token=([\w-]+)", mail.outbox[i].body).group(1)


def signup(cl, django_capture_on_commit_callbacks, email="sara@acme.com", **extra):
    with django_capture_on_commit_callbacks(execute=True):
        r = cl.post("/api/v1/auth/signup/", {"email": email, "password": PW, "name": "Sara",
                                              "workspace": "Acme Coffee", "timezone": "Asia/Beirut", **extra},
                    format="json")
    return r


def test_signup_creates_workspace_and_works_with_the_api(django_capture_on_commit_callbacks):
    cl = c()
    r = signup(cl, django_capture_on_commit_callbacks)
    assert r.status_code == 201, r.json()
    body = r.json()
    assert body["me"]["workspaces"] == [{"id": body["me"]["workspace"], "name": "Acme Coffee", "role": "owner"}]
    assert body["me"]["email_verified"] is False
    t = Tenant.objects.get(external_id=body["me"]["workspace"])
    assert t.source == "studio" and t.timezone == "Asia/Beirut" and t.trial_ends_at > timezone.now()
    assert "ss_refresh" in r.cookies and r.cookies["ss_refresh"]["httponly"]
    # The access token works on the normal API.
    api = bearer(c(), body["access"])
    assert api.get("/api/v1/posts/").status_code == 200
    assert api.get("/api/v1/config/").json()["can_approve"] is True
    # Verification email, and verifying.
    assert mail.outbox[0].to == ["sara@acme.com"] and "Confirm" in mail.outbox[0].subject
    assert "https://app.example.com/auth/verify?token=" in mail.outbox[0].body
    assert c().post("/api/v1/auth/verify-email/", {"token": link_from_mail()}, format="json").json() == {"ok": True}
    assert User.objects.get().email_verified_at is not None
    assert c().post("/api/v1/auth/verify-email/", {"token": link_from_mail()}, format="json").status_code == 400


def test_signup_rules(django_capture_on_commit_callbacks, settings):
    cl = c()
    assert cl.post("/api/v1/auth/signup/", {"email": "a@b.co", "password": "short"}, format="json").status_code == 400
    assert cl.post("/api/v1/auth/signup/", {"email": "nope", "password": PW}, format="json").status_code == 400
    signup(cl, django_capture_on_commit_callbacks)
    r = signup(c(), django_capture_on_commit_callbacks, email="SARA@acme.com")
    assert r.status_code == 409 and r.json()["code"] == "email_taken"
    settings.STUDIO_SIGNUP = False
    assert signup(c(), django_capture_on_commit_callbacks, email="x@y.com").status_code == 403


def test_login_refresh_rotation_and_logout(django_capture_on_commit_callbacks):
    signup(c(), django_capture_on_commit_callbacks)
    cl = c()
    assert cl.post("/api/v1/auth/login/", {"email": "sara@acme.com", "password": "wrong one!"}, format="json").status_code == 401
    assert cl.post("/api/v1/auth/login/", {"email": "nobody@acme.com", "password": PW}, format="json").status_code == 401
    r = cl.post("/api/v1/auth/login/", {"email": "Sara@Acme.com", "password": PW}, format="json")
    assert r.status_code == 200
    first = r.cookies["ss_refresh"].value
    r2 = cl.post("/api/v1/auth/refresh/")
    assert r2.status_code == 200 and r2.json()["access"]
    second = r2.cookies["ss_refresh"].value
    assert second != first
    # Without the CSRF header: refused.
    plain = APIClient()
    plain.cookies["ss_refresh"] = second
    assert plain.post("/api/v1/auth/refresh/").status_code == 403
    # Reusing the old token ends the whole family.
    thief = c()
    thief.cookies["ss_refresh"] = first
    assert thief.post("/api/v1/auth/refresh/").status_code == 401
    assert cl.post("/api/v1/auth/refresh/").status_code == 401
    # Logout.
    cl2 = c()
    cl2.post("/api/v1/auth/login/", {"email": "sara@acme.com", "password": PW}, format="json")
    assert cl2.post("/api/v1/auth/logout/").json() == {"ok": True}
    assert cl2.post("/api/v1/auth/refresh/").status_code == 401


def test_forgot_and_reset_signs_out_elsewhere(django_capture_on_commit_callbacks):
    r = signup(c(), django_capture_on_commit_callbacks)
    old_access = r.json()["access"]
    with django_capture_on_commit_callbacks(execute=True):
        assert c().post("/api/v1/auth/password/forgot/", {"email": "nobody@x.com"}, format="json").json() == {"ok": True}
        assert c().post("/api/v1/auth/password/forgot/", {"email": "sara@acme.com"}, format="json").json() == {"ok": True}
    assert len(mail.outbox) == 2 and "reset" in mail.outbox[-1].subject.lower()
    token = link_from_mail()
    r = c().post("/api/v1/auth/password/reset/", {"token": token, "password": "a brand new pass 7"}, format="json")
    assert r.status_code == 200
    assert bearer(c(), old_access).get("/api/v1/posts/").status_code == 401  # old session gone
    assert c().post("/api/v1/auth/login/", {"email": "sara@acme.com", "password": "a brand new pass 7"},
                    format="json").status_code == 200


def test_magic_link(django_capture_on_commit_callbacks):
    signup(c(), django_capture_on_commit_callbacks)
    with django_capture_on_commit_callbacks(execute=True):
        c().post("/api/v1/auth/magic-link/", {"email": "sara@acme.com"}, format="json")
    token = link_from_mail()
    assert "/auth/magic?token=" in mail.outbox[-1].body
    r = c().post("/api/v1/auth/magic-link/verify/", {"token": token}, format="json")
    assert r.status_code == 200 and r.json()["me"]["email_verified"] is True
    assert c().post("/api/v1/auth/magic-link/verify/", {"token": token}, format="json").status_code == 400


def test_phone_signup_then_login(sync_tasks, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        assert c().post("/api/v1/auth/phone/start/", {"phone": "+961 71 123 456", "locale": "ar"},
                        format="json").json() == {"ok": True}
    phone, code, loc = sync_tasks["phone"][0]
    assert phone == "+96171123456" and len(code) == 6 and loc == "ar"
    # Asking again right away is refused.
    assert c().post("/api/v1/auth/phone/start/", {"phone": "+96171123456"}, format="json").status_code == 429
    bad = "000000" if code != "000000" else "111111"
    assert c().post("/api/v1/auth/phone/verify/", {"phone": phone, "code": bad}, format="json").status_code == 400
    r = c().post("/api/v1/auth/phone/verify/", {"phone": phone, "code": code, "name": "Omar"}, format="json")
    assert r.status_code == 201 and r.json()["me"]["phone"] == phone and r.json()["me"]["workspaces"][0]["role"] == "owner"
    assert c().post("/api/v1/auth/phone/verify/", {"phone": phone, "code": code}, format="json").status_code == 400
    # Next time: same account.
    OneTimeCode.objects.update(created_at=timezone.now() - timedelta(minutes=2))
    with django_capture_on_commit_callbacks(execute=True):
        c().post("/api/v1/auth/phone/start/", {"phone": phone}, format="json")
    code2 = sync_tasks["phone"][-1][1]
    r = c().post("/api/v1/auth/phone/verify/", {"phone": phone, "code": code2}, format="json")
    assert r.status_code == 200 and User.objects.count() == 1


def test_phone_code_locks_after_5_wrong(sync_tasks, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        c().post("/api/v1/auth/phone/start/", {"phone": "+971501234567"}, format="json")
    code = sync_tasks["phone"][0][1]
    bad = "000000" if code != "000000" else "111111"
    for _ in range(5):
        c().post("/api/v1/auth/phone/verify/", {"phone": "+971501234567", "code": bad}, format="json")
    assert c().post("/api/v1/auth/phone/verify/", {"phone": "+971501234567", "code": code},
                    format="json").status_code == 400
    assert c().post("/api/v1/auth/phone/start/", {"phone": "12345"}, format="json").status_code == 400


@responses.activate
def test_google_signup_and_link_existing(settings, django_capture_on_commit_callbacks):
    settings.GOOGLE_LOGIN_CLIENT_ID, settings.GOOGLE_LOGIN_CLIENT_SECRET = "gid", "gsec"
    start = c().get("/api/v1/auth/google/start/", {"next": "/compose"}).json()["authorize_url"]
    q = parse_qs(urlparse(start).query)
    assert q["scope"] == ["openid email profile"] and q["client_id"] == ["gid"]
    responses.post("https://oauth2.googleapis.com/token", json={"access_token": "GAT"})
    responses.get("https://openidconnect.googleapis.com/v1/userinfo",
                  json={"sub": "g-1", "email": "Lina@Gmail.com", "email_verified": True, "name": "Lina"})
    r = c().get("/api/v1/auth/google/callback/", {"code": "C", "state": q["state"][0]})
    back = parse_qs(urlparse(r["Location"]).query)
    assert r["Location"].startswith("https://app.example.com/auth/google?")
    assert back["next"] == ["/compose"] and back["new"] == ["1"]
    s = c().post("/api/v1/auth/handoff/", {"code": back["code"][0]}, format="json")
    assert s.status_code == 200 and s.json()["me"]["email"] == "lina@gmail.com" and s.json()["me"]["google"]
    assert c().post("/api/v1/auth/handoff/", {"code": back["code"][0]}, format="json").status_code == 400
    # An existing email account gets linked, not duplicated.
    signup(c(), django_capture_on_commit_callbacks, email="omar@acme.com")
    responses.replace(responses.GET, "https://openidconnect.googleapis.com/v1/userinfo",
                      json={"sub": "g-2", "email": "omar@acme.com", "email_verified": True})
    r = c().get("/api/v1/auth/google/callback/", {"code": "C", "state": q["state"][0]})
    assert parse_qs(urlparse(r["Location"]).query)["new"] == ["0"]
    assert User.objects.get(email="omar@acme.com").google_sub == "g-2" and User.objects.count() == 2
    # Bad state.
    r = c().get("/api/v1/auth/google/callback/", {"code": "C", "state": "x"})
    assert "error=expired" in r["Location"]


def test_roles_viewer_reads_only_and_editor_cant_connect(django_capture_on_commit_callbacks):
    r = signup(c(), django_capture_on_commit_callbacks)
    tenant = Tenant.objects.get(external_id=r.json()["me"]["workspace"])
    v = User.objects.create(email="v@acme.com")
    v.set_password(PW)
    v.save()
    m = Membership.objects.create(user=v, tenant=tenant, role="viewer")
    s = c().post("/api/v1/auth/login/", {"email": "v@acme.com", "password": PW}, format="json").json()
    api = bearer(c(), s["access"])
    assert api.get("/api/v1/posts/").status_code == 200
    assert api.post("/api/v1/snippets/", {"kind": "hashtags", "name": "x", "text": "#a"}, format="json").status_code == 403
    m.role = "editor"
    m.save()
    assert api.post("/api/v1/snippets/", {"kind": "hashtags", "name": "x", "text": "#a"}, format="json").status_code == 201
    assert api.post("/api/v1/connect/linkedin/", {"return_url": "http://localhost:5173/a"}, format="json").status_code == 403
    assert api.get("/api/v1/config/").json()["can_approve"] is False
    # Removed from the workspace: the token stops working.
    m.delete()
    assert api.get("/api/v1/posts/").status_code == 401


def test_workspaces_switch_and_me(django_capture_on_commit_callbacks):
    r = signup(c(), django_capture_on_commit_callbacks)
    api = bearer(c(), r.json()["access"])
    w = api.post("/api/v1/auth/workspaces/", {"name": "Second shop"}, format="json")
    assert w.status_code == 201 and len(w.json()["me"]["workspaces"]) == 2
    second = w.json()["me"]["workspace"]
    assert second != r.json()["me"]["workspace"]
    sw = api.post("/api/v1/auth/switch/", {"workspace": r.json()["me"]["workspace"]}, format="json")
    assert sw.json()["me"]["workspace"] == r.json()["me"]["workspace"]
    assert api.post("/api/v1/auth/switch/", {"workspace": "ws_nope"}, format="json").status_code == 404
    assert api.patch("/api/v1/auth/me/", {"name": "Sara K", "locale": "ar"}, format="json").json()["locale"] == "ar"
    ch = api.post("/api/v1/auth/password/change/", {"current": "nope nope nope", "password": "another good one 5"},
                  format="json")
    assert ch.status_code == 400
    ch = api.post("/api/v1/auth/password/change/", {"current": PW, "password": "another good one 5"}, format="json")
    assert ch.status_code == 200
    assert api.get("/api/v1/posts/").status_code == 401  # old access token revoked
    assert RefreshToken.objects.filter(revoked_at__isnull=True).count() == 1


def test_orqelo_tokens_still_work(api, tenant):
    assert api().get("/api/v1/posts/").status_code == 200


def test_arabic_email(django_capture_on_commit_callbacks):
    signup(c(), django_capture_on_commit_callbacks, locale="ar")
    m = mail.outbox[0]
    assert "أكّد" in m.subject and 'dir="rtl"' in m.alternatives[0][0]


def test_options(settings):
    settings.GOOGLE_LOGIN_CLIENT_ID = ""
    o = c().get("/api/v1/auth/options/").json()
    assert o["signup"] is True and o["google"] is False and o["phone"] is True and o["app_name"]
