import re
from datetime import timedelta
from unittest import mock

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.identity import messaging
from apps.identity.models import Invitation, Membership, User
from apps.tenants.models import Tenant

pytestmark = pytest.mark.django_db
PW = "correct horse battery 9"


@pytest.fixture(autouse=True)
def sync_mail(settings):
    settings.STUDIO_APP_URL = "https://app.example.com"
    with mock.patch.object(messaging.deliver_email, "delay", side_effect=lambda *a: messaging.deliver_email(*a)):
        yield


def c(access=None):
    cl = APIClient()
    cl.defaults["HTTP_X_REQUESTED_WITH"] = "fetch"
    if access:
        cl.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    return cl


def signup(cb, email, name="Sara", workspace="Acme", **extra):
    with cb(execute=True):
        r = c().post("/api/v1/auth/signup/", {"email": email, "password": PW, "name": name, "workspace": workspace,
                                               **extra}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def invite(cb, access, email, role="editor"):
    with cb(execute=True):
        r = c(access).post("/api/v1/team/invites/", {"email": email, "role": role}, format="json")
    return r


def token_from_mail():
    return re.search(r"invite\?token=([\w-]+)", mail.outbox[-1].body).group(1)


def test_invite_new_person_signs_up_into_the_workspace(django_capture_on_commit_callbacks):
    owner = signup(django_capture_on_commit_callbacks, "sara@acme.com")
    r = invite(django_capture_on_commit_callbacks, owner["access"], "Omar@Acme.com", "admin")
    assert r.status_code == 201 and r.json()["email"] == "omar@acme.com"
    assert "invited you to Acme" in mail.outbox[-1].subject and "Sara" in mail.outbox[-1].subject
    token = token_from_mail()
    info = c().get("/api/v1/auth/invite/", {"token": token}).json()
    assert info == {"workspace": "Acme", "invited_by": "Sara", "email": "omar@acme.com", "role": "admin", "has_account": False}
    new = signup(django_capture_on_commit_callbacks, "omar@acme.com", name="Omar", invite=token)
    assert new["me"]["workspaces"] == [{"id": owner["me"]["workspace"], "name": "Acme", "role": "admin"}]
    assert new["me"]["email_verified"] is True  # the invite proved the email
    assert Tenant.objects.count() == 1  # no extra workspace made
    assert c().get("/api/v1/auth/invite/", {"token": token}).status_code == 404  # used
    team = c(owner["access"]).get("/api/v1/team/").json()
    assert [m["role"] for m in team["members"]] == ["owner", "admin"] and team["invites"] == []
    assert AuditEvent.objects.filter(action="member_joined").count() == 1


def test_existing_user_accepts(django_capture_on_commit_callbacks):
    owner = signup(django_capture_on_commit_callbacks, "sara@acme.com")
    other = signup(django_capture_on_commit_callbacks, "lina@x.com", name="Lina", workspace="Lina's shop")
    invite(django_capture_on_commit_callbacks, owner["access"], "lina@x.com", "viewer")
    token = token_from_mail()
    assert c().get("/api/v1/auth/invite/", {"token": token}).json()["has_account"] is True
    r = c(other["access"]).post("/api/v1/auth/invite/accept/", {"token": token}, format="json")
    assert r.status_code == 200
    me = r.json()["me"]
    assert me["workspace"] == owner["me"]["workspace"] and len(me["workspaces"]) == 2
    viewer = c(r.json()["access"])
    assert viewer.get("/api/v1/posts/").status_code == 200
    assert viewer.post("/api/v1/team/invites/", {"email": "z@z.com"}, format="json").status_code == 403


def test_roles_remove_leave_transfer(django_capture_on_commit_callbacks):
    owner = signup(django_capture_on_commit_callbacks, "sara@acme.com")
    tenant = Tenant.objects.get()
    ids = {}
    for email, role in [("a@acme.com", "admin"), ("e@acme.com", "editor")]:
        u = User.objects.create(email=email, name=email[0].upper())
        u.set_password(PW)
        u.save()
        Membership.objects.create(user=u, tenant=tenant, role=role)
        ids[role] = u.id
    sara = User.objects.get(email="sara@acme.com").id
    o = c(owner["access"])
    assert o.patch(f"/api/v1/team/members/{ids['editor']}/", {"role": "viewer"}, format="json").status_code == 204
    assert o.patch(f"/api/v1/team/members/{ids['editor']}/", {"role": "owner"}, format="json").status_code == 400
    assert o.patch(f"/api/v1/team/members/{sara}/", {"role": "editor"}, format="json").status_code == 400
    admin = c(c().post("/api/v1/auth/login/", {"email": "a@acme.com", "password": PW}, format="json").json()["access"])
    assert admin.delete(f"/api/v1/team/members/{sara}/").status_code == 400  # owner can't be removed
    assert admin.delete(f"/api/v1/team/members/{ids['editor']}/").status_code == 204
    # transfer: only the owner
    assert admin.post("/api/v1/team/transfer/", {"user_id": ids["admin"]}, format="json").status_code == 403
    assert o.post("/api/v1/team/transfer/", {"user_id": ids["admin"]}, format="json").status_code == 204
    roles = dict(Membership.objects.values_list("user_id", "role"))
    assert roles == {sara: "admin", ids["admin"]: "owner"}
    # the old owner can now leave
    assert o.delete(f"/api/v1/team/members/{sara}/").status_code == 204
    assert {e.action for e in AuditEvent.objects.all()} >= {"member_role_changed", "member_removed", "owner_changed"}


def test_invite_rules_and_seats(django_capture_on_commit_callbacks):
    owner = signup(django_capture_on_commit_callbacks, "sara@acme.com")
    assert invite(django_capture_on_commit_callbacks, owner["access"], "sara@acme.com").status_code == 409
    assert invite(django_capture_on_commit_callbacks, owner["access"], "x@acme.com", "owner").status_code == 400
    first = invite(django_capture_on_commit_callbacks, owner["access"], "x@acme.com").json()["id"]
    second = invite(django_capture_on_commit_callbacks, owner["access"], "x@acme.com").json()["id"]
    assert Invitation.objects.get(id=first).revoked_at is not None  # one live invite per email
    o = c(owner["access"])
    with django_capture_on_commit_callbacks(execute=True):
        assert o.post(f"/api/v1/team/invites/{second}/").status_code == 200  # resend
    assert o.delete(f"/api/v1/team/invites/{second}/").status_code == 204
    assert c().get("/api/v1/auth/invite/", {"token": token_from_mail()}).status_code == 404
    t = Tenant.objects.get()
    t.limits = {"seats": 2}
    t.save()
    assert invite(django_capture_on_commit_callbacks, owner["access"], "y@acme.com").status_code == 201
    r = invite(django_capture_on_commit_callbacks, owner["access"], "z@acme.com")
    assert r.status_code == 400 and r.json()["code"] == "seat_limit"


def test_expired_invite(django_capture_on_commit_callbacks):
    owner = signup(django_capture_on_commit_callbacks, "sara@acme.com")
    invite(django_capture_on_commit_callbacks, owner["access"], "x@acme.com")
    Invitation.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert c().get("/api/v1/auth/invite/", {"token": token_from_mail()}).status_code == 404


def test_orqelo_workspaces_have_no_team_api(api, tenant):
    assert api().get("/api/v1/team/").status_code == 403  # not a studio user
