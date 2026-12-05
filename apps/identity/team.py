"""Team management for workspaces made by signing up here (Orqelo manages
its own tenants' people). /api/v1/team/*.

Rules: owners and admins manage the team. Nobody can change or remove the
owner; the owner hands the workspace over with "transfer" (and becomes an
admin). Admins can't make owners. Anyone but the owner can leave.
"""

import secrets
from datetime import timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import exceptions, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.log import A, record
from apps.tenants.auth import require

from . import messaging
from .api import AuthThrottle, IsStudioUser, Session, norm_email, signed_in
from .models import Invitation, Membership, User
from .tokens import sha

R = Membership.Role
INVITE_TTL = timedelta(days=7)
INVITE_ROLES = [R.ADMIN, R.EDITOR, R.VIEWER]
MAX_PENDING = 50


def studio_tenant(request):
    if request.user.tenant.source != "studio":
        raise exceptions.NotFound("This workspace's people are managed in Orqelo.")
    return request.user.tenant


Member = inline_serializer("TeamMember", {
    "user_id": serializers.IntegerField(), "name": serializers.CharField(),
    "email": serializers.CharField(allow_null=True), "phone": serializers.CharField(allow_null=True),
    "role": serializers.ChoiceField(choices=R.choices), "joined_at": serializers.DateTimeField(),
    "you": serializers.BooleanField(),
})
Invite = inline_serializer("TeamInvite", {
    "id": serializers.IntegerField(), "email": serializers.EmailField(),
    "role": serializers.ChoiceField(choices=R.choices), "invited_by": serializers.CharField(),
    "created_at": serializers.DateTimeField(), "expires_at": serializers.DateTimeField(),
})


def team_data(request) -> dict:
    tenant = studio_tenant(request)
    me = request.user.user
    members = Membership.objects.select_related("user").filter(tenant=tenant)
    invites = Invitation.objects.select_related("invited_by").filter(
        tenant=tenant, accepted_at__isnull=True, revoked_at__isnull=True, expires_at__gt=timezone.now())
    return {
        "members": [{"user_id": m.user_id, "name": m.user.display_name, "email": m.user.email, "phone": m.user.phone,
                     "role": m.role, "joined_at": m.created_at, "you": m.user_id == me.id} for m in members],
        "invites": [{"id": i.id, "email": i.email, "role": i.role,
                     "invited_by": i.invited_by.display_name if i.invited_by else "",
                     "created_at": i.created_at, "expires_at": i.expires_at} for i in invites],
    }


def send_invite(inv: Invitation, inviter: User) -> None:
    raw = secrets.token_urlsafe(32)
    inv.token_hash = sha(raw)
    inv.expires_at = timezone.now() + INVITE_TTL
    inv.save(update_fields=["token_hash", "expires_at"])
    messaging.send_email("invite", inv.email, messaging.app_url(f"/invite?token={raw}"), inviter.locale,
                         inviter=inviter.display_name, workspace=inv.tenant.name)


class TeamView(APIView):
    permission_classes = [IsStudioUser]

    @extend_schema(responses=inline_serializer("Team", {
        "members": serializers.ListField(child=Member), "invites": serializers.ListField(child=Invite)}))
    def get(self, request):
        return Response(team_data(request))


class InvitesView(APIView):
    permission_classes = [IsStudioUser]
    throttle_classes = [AuthThrottle]

    @extend_schema(request=inline_serializer("InviteInput", {
        "email": serializers.EmailField(), "role": serializers.ChoiceField(choices=INVITE_ROLES)}),
        responses={201: Invite})
    def post(self, request):
        tenant = studio_tenant(request)
        require(request.user, "team")
        email = norm_email(request.data.get("email"))
        role = request.data.get("role", R.EDITOR)
        if role not in INVITE_ROLES:
            raise exceptions.ValidationError({"role": ["admin, editor or viewer."]})
        if Membership.objects.filter(tenant=tenant, user__email__iexact=email).exists():
            return Response({"email": ["Already in this workspace."]}, status=409)
        from .plans import check_seats
        check_seats(tenant, adding=1)
        pending = Invitation.objects.filter(tenant=tenant, accepted_at__isnull=True, revoked_at__isnull=True,
                                            expires_at__gt=timezone.now())
        if pending.count() >= MAX_PENDING:
            return Response({"detail": f"Up to {MAX_PENDING} invitations can wait at once."}, status=400)
        pending.filter(email__iexact=email).update(revoked_at=timezone.now())  # one live invite per email
        inviter = request.user.user
        inv = Invitation.objects.create(tenant=tenant, email=email, role=role, invited_by=inviter,
                                        token_hash=sha(secrets.token_urlsafe(32)), expires_at=timezone.now())
        send_invite(inv, inviter)
        record(tenant, A.MEMBER_INVITED, request.user, email=email, role=role)
        return Response({"id": inv.id, "email": inv.email, "role": inv.role, "invited_by": inviter.display_name,
                         "created_at": inv.created_at, "expires_at": inv.expires_at}, status=201)


class InviteDetailView(APIView):
    permission_classes = [IsStudioUser]

    def _get(self, request, pk):
        tenant = studio_tenant(request)
        require(request.user, "team")
        return get_object_or_404(Invitation, tenant=tenant, pk=pk, accepted_at__isnull=True, revoked_at__isnull=True)

    @extend_schema(request=None, responses={204: None})
    def delete(self, request, pk: int):
        inv = self._get(request, pk)
        inv.revoked_at = timezone.now()
        inv.save(update_fields=["revoked_at"])
        return Response(status=204)

    @extend_schema(request=None, responses=Invite, operation_id="v1_team_invites_resend")
    def post(self, request, pk: int):
        """Send it again (new link, 7 more days)."""
        inv = self._get(request, pk)
        send_invite(inv, request.user.user)
        return Response({"id": inv.id, "email": inv.email, "role": inv.role, "invited_by": request.user.user.display_name,
                         "created_at": inv.created_at, "expires_at": inv.expires_at})


class MemberView(APIView):
    permission_classes = [IsStudioUser]

    def _member(self, request, user_id: int) -> Membership:
        tenant = studio_tenant(request)
        return get_object_or_404(Membership.objects.select_related("user"), tenant=tenant, user_id=user_id)

    @extend_schema(request=inline_serializer("RoleInput", {"role": serializers.ChoiceField(choices=INVITE_ROLES)}),
                   responses={204: None})
    def patch(self, request, user_id: int):
        require(request.user, "team")
        m = self._member(request, user_id)
        role = request.data.get("role")
        if role not in INVITE_ROLES:
            raise exceptions.ValidationError({"role": ["admin, editor or viewer."]})
        if m.role == R.OWNER:
            return Response({"detail": "The owner's role can't change. Transfer ownership instead."}, status=400)
        if m.user_id == request.user.user.id:
            return Response({"detail": "You can't change your own role."}, status=400)
        previous, m.role = m.role, role
        m.save(update_fields=["role"])
        record(m.tenant, A.MEMBER_ROLE_CHANGED, request.user, name=m.user.display_name, role=role, previous=previous)
        return Response(status=204)

    @extend_schema(request=None, responses={204: None})
    def delete(self, request, user_id: int):
        m = self._member(request, user_id)
        leaving = m.user_id == request.user.user.id
        if not leaving:
            require(request.user, "team")
        if m.role == R.OWNER:
            return Response({"detail": "The owner can't be removed or leave. Transfer ownership first."}, status=400)
        m.delete()
        record(m.tenant, A.MEMBER_REMOVED, request.user, name=m.user.display_name, left=leaving or None)
        return Response(status=204)


class TransferView(APIView):
    permission_classes = [IsStudioUser]

    @extend_schema(request=inline_serializer("TransferInput", {"user_id": serializers.IntegerField()}),
                   responses={204: None})
    def post(self, request):
        tenant = studio_tenant(request)
        me = Membership.objects.get(tenant=tenant, user=request.user.user)
        if me.role != R.OWNER:
            raise exceptions.PermissionDenied("Only the owner can hand over the workspace.")
        to = get_object_or_404(Membership.objects.select_related("user"), tenant=tenant, user_id=request.data.get("user_id"))
        if to.id == me.id:
            return Response({"detail": "You're already the owner."}, status=400)
        with transaction.atomic():
            Membership.objects.filter(id=me.id).update(role=R.ADMIN)
            Membership.objects.filter(id=to.id).update(role=R.OWNER)
        record(tenant, A.OWNER_CHANGED, request.user, name=to.user.display_name)
        return Response(status=204)


# ---------------------------------------------------------------- accepting
def find_invite(raw: str) -> Invitation | None:
    inv = Invitation.objects.select_related("tenant", "invited_by").filter(token_hash=sha(raw or "")).first()
    return inv if inv and inv.pending and inv.tenant.is_active else None


def join(inv: Invitation, user: User) -> Membership:
    """Accept: add the person (once), close the invitation."""
    from .plans import check_seats
    with transaction.atomic():
        locked = Invitation.objects.select_for_update().get(id=inv.id)
        if not locked.pending:
            raise exceptions.ValidationError({"detail": "This invitation was already used or cancelled."})
        m = Membership.objects.filter(user=user, tenant=inv.tenant).first()
        if m is None:
            check_seats(inv.tenant, adding=1, counting_invites=False)
            m = Membership.objects.create(user=user, tenant=inv.tenant, role=inv.role)
            record(inv.tenant, A.MEMBER_JOINED, actor=str(user.id), actor_name=user.display_name,
                   name=user.display_name, role=inv.role)
        locked.accepted_at, locked.accepted_by = timezone.now(), user
        locked.save(update_fields=["accepted_at", "accepted_by"])
        if user.email and user.email.lower() == inv.email.lower() and not user.email_verified_at:
            User.objects.filter(id=user.id).update(email_verified_at=timezone.now())
    return m


class InviteInfoView(APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = [AuthThrottle]

    @extend_schema(responses=inline_serializer("InviteInfo", {
        "workspace": serializers.CharField(), "invited_by": serializers.CharField(),
        "email": serializers.EmailField(), "role": serializers.CharField(), "has_account": serializers.BooleanField()}))
    def get(self, request):
        inv = find_invite(request.query_params.get("token", ""))
        if inv is None:
            return Response({"detail": "This invitation has expired or was already used.", "code": "bad_invite"}, status=404)
        return Response({"workspace": inv.tenant.name, "invited_by": inv.invited_by.display_name if inv.invited_by else "",
                         "email": inv.email, "role": inv.role,
                         "has_account": User.objects.filter(email__iexact=inv.email).exists()})


class InviteAcceptView(APIView):
    permission_classes = [IsStudioUser]

    @extend_schema(request=inline_serializer("InviteAccept", {"token": serializers.CharField()}), responses=Session)
    def post(self, request):
        inv = find_invite(str(request.data.get("token") or ""))
        if inv is None:
            return Response({"detail": "This invitation has expired or was already used.", "code": "bad_invite"}, status=404)
        m = join(inv, request.user.user)
        return signed_in(request, request.user.user, m.tenant)
