"""Social Studio's own sign-in: /api/v1/auth/*.

Access tokens are short JWTs the app keeps in memory and sends as
"Authorization: Bearer". The refresh token is an httpOnly cookie scoped to
/api/v1/auth/, rotated on every use. Requests that use the cookie must
carry "X-Requested-With: fetch" (a simple CSRF guard on top of SameSite).

Answers never say whether an email or phone has an account, except signup
("already registered"), which every product reveals anyway.
"""

import re
import secrets
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core import signing
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import exceptions, permissions, serializers, status
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from apps.tenants.auth import OrqeloPrincipal
from apps.tenants.models import Tenant

from . import codes, messaging, tokens
from .models import Membership, OneTimeCode, User

P = OneTimeCode.Purpose
PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"


class AuthThrottle(AnonRateThrottle):
    scope = "auth"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class SessionThrottle(AuthThrottle):
    """Looser: the app calls these on every page load."""
    scope = "auth_session"


class _Public(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [AuthThrottle]


class IsStudioUser(permissions.BasePermission):
    def has_permission(self, request, view):
        return isinstance(request.user, OrqeloPrincipal) and request.user.kind == "studio"


# ---------------------------------------------------------------- helpers
def norm_email(v) -> str:
    v = (v or "").strip().lower() if isinstance(v, str) else ""
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v) or len(v) > 254:
        raise exceptions.ValidationError({"email": ["Enter a valid email address."]})
    return v


def norm_phone(v) -> str:
    v = re.sub(r"[\s\-().]", "", v or "") if isinstance(v, str) else ""
    if v.startswith("00"):
        v = "+" + v[2:]
    if not PHONE_RE.fullmatch(v):
        raise exceptions.ValidationError({"phone": ["Use the international format, e.g. +961 71 123 456."]})
    return v


def check_password_strength(pw, user=None) -> None:
    if not isinstance(pw, str) or len(pw) > 200:
        raise exceptions.ValidationError({"password": ["Choose a password."]})
    try:
        validate_password(pw, user)
    except DjangoValidationError as exc:
        raise exceptions.ValidationError({"password": list(exc.messages)})


def locale_of(request, fallback="en") -> str:
    v = (request.data.get("locale") if hasattr(request, "data") and isinstance(request.data, dict) else None) or fallback
    return v if v in ("en", "ar") else "en"


def new_workspace(user: User, name: str, tz: str = "") -> Tenant:
    from apps.tenants.auth import valid_timezone

    tenant = Tenant.objects.create(
        external_id=f"ws_{secrets.token_hex(8)}", source=Tenant.Source.STUDIO,
        name=(name or "").strip()[:200] or (f"مساحة عمل {user.display_name}" if user.locale == "ar"
                                             else f"{user.display_name}'s workspace"),
        timezone=tz if valid_timezone(tz) else "")
    Membership.objects.create(user=user, tenant=tenant, role=Membership.Role.OWNER)
    from .plans import start_trial
    start_trial(tenant)
    return tenant


def default_tenant(user: User, preferred=None):
    ms = Membership.objects.select_related("tenant").filter(user=user, tenant__is_active=True)
    if preferred is not None:
        m = ms.filter(tenant=preferred).first()
        if m:
            return m.tenant
    m = ms.order_by("created_at").first()
    return m.tenant if m else None


def signed_in(request, user: User, tenant=None, status_code=200) -> Response:
    """Issue tokens: access in the body, refresh as a cookie."""
    tenant = tenant or default_tenant(user)
    User.objects.filter(id=user.id).update(last_login_at=timezone.now())
    raw = tokens.new_refresh(user, tenant, request.META.get("HTTP_USER_AGENT", ""))
    resp = Response({"access": tokens.access_token(user, tenant), "me": me_data(user, tenant)}, status=status_code)
    set_refresh_cookie(resp, raw)
    return resp


def set_refresh_cookie(resp, raw: str) -> None:
    resp.set_cookie(settings.STUDIO_REFRESH_COOKIE, raw, max_age=int(settings.STUDIO_REFRESH_TTL.total_seconds()),
                    httponly=True, secure=settings.STUDIO_COOKIE_SECURE, samesite="Lax", path="/api/v1/auth/")


def me_data(user: User, tenant=None) -> dict:
    ms = Membership.objects.select_related("tenant").filter(user=user, tenant__is_active=True)
    return {
        "id": user.id, "name": user.name, "email": user.email, "email_verified": bool(user.email_verified_at),
        "phone": user.phone, "has_password": bool(user.password), "google": bool(user.google_sub),
        "locale": user.locale, "is_staff": user.is_staff,
        "email_prefs": {g: (user.email_prefs or {}).get(g, True) is not False for g in ("problems", "approvals", "plan")},
        "workspace": tenant.external_id if tenant else None,
        "workspaces": [{"id": m.tenant.external_id, "name": m.tenant.name, "role": m.role} for m in ms],
    }


def require_csrf_header(request) -> None:
    if request.headers.get("X-Requested-With") != "fetch":
        raise exceptions.PermissionDenied("Missing X-Requested-With header.")


def send_verify(user: User) -> None:
    raw = codes.issue_link(P.VERIFY_EMAIL, user.email, user)
    messaging.send_email("verify_email", user.email, messaging.app_url(f"/auth/verify?token={raw}"), user.locale)


Me = inline_serializer("AuthMe", {
    "id": serializers.IntegerField(), "name": serializers.CharField(), "email": serializers.EmailField(allow_null=True),
    "email_verified": serializers.BooleanField(), "phone": serializers.CharField(allow_null=True),
    "has_password": serializers.BooleanField(), "google": serializers.BooleanField(), "locale": serializers.CharField(),
    "is_staff": serializers.BooleanField(),
    "email_prefs": inline_serializer("EmailPrefs", {"problems": serializers.BooleanField(),
                                                    "approvals": serializers.BooleanField(),
                                                    "plan": serializers.BooleanField()}),
    "workspace": serializers.CharField(allow_null=True),
    "workspaces": serializers.ListField(child=inline_serializer("AuthWorkspace", {
        "id": serializers.CharField(), "name": serializers.CharField(),
        "role": serializers.ChoiceField(choices=Membership.Role.choices)})),
})
Session = inline_serializer("AuthSession", {"access": serializers.CharField(), "me": Me})
Ok = inline_serializer("AuthOk", {"ok": serializers.BooleanField()})


class OptionsView(_Public):
    throttle_classes = [SessionThrottle]

    """What the sign-in page should offer."""

    @extend_schema(responses=inline_serializer("AuthOptions", {
        "app_name": serializers.CharField(), "signup": serializers.BooleanField(),
        "google": serializers.BooleanField(), "phone": serializers.BooleanField(),
        "orqelo": serializers.BooleanField(), "trial_days": serializers.IntegerField(),
        "legal_name": serializers.CharField(), "contact_email": serializers.CharField(),
        "legal_country": serializers.CharField(),
        "plans": serializers.ListField(child=serializers.DictField(), help_text="public plans for the pricing section")}))
    def get(self, request):
        from apps.billing.api import plan_data
        from apps.billing.models import Plan

        return Response({"app_name": settings.STUDIO_APP_NAME, "signup": settings.STUDIO_SIGNUP,
                         "google": bool(settings.GOOGLE_LOGIN_CLIENT_ID and settings.GOOGLE_LOGIN_CLIENT_SECRET),
                         "phone": bool(settings.OTP_CHANNEL), "orqelo": bool(settings.ORQELO_JWT["KEY"]),
                         "trial_days": settings.STUDIO_TRIAL_DAYS, "legal_name": settings.STUDIO_LEGAL_NAME,
                         "contact_email": settings.STUDIO_CONTACT_EMAIL, "legal_country": settings.STUDIO_LEGAL_COUNTRY,
                         "plans": [plan_data(p) for p in Plan.objects.filter(is_public=True)]})


# ---------------------------------------------------------------- email + password
class SignupView(_Public):
    @extend_schema(request=inline_serializer("SignupInput", {
        "email": serializers.EmailField(), "password": serializers.CharField(), "name": serializers.CharField(required=False),
        "workspace": serializers.CharField(required=False), "timezone": serializers.CharField(required=False),
        "invite": serializers.CharField(required=False, help_text="join this invitation's workspace instead"),
        "locale": serializers.ChoiceField(choices=["en", "ar"], required=False)}), responses={201: Session})
    def post(self, request):
        from .team import find_invite, join

        invite = find_invite(str(request.data.get("invite") or "")) if request.data.get("invite") else None
        if request.data.get("invite") and invite is None:
            return Response({"detail": "This invitation has expired or was already used.", "code": "bad_invite"}, status=400)
        if not settings.STUDIO_SIGNUP and invite is None:
            return Response({"detail": "Sign-up is by invitation only.", "code": "signup_closed"}, status=403)
        d = request.data
        email = norm_email(d.get("email"))
        check_password_strength(d.get("password"))
        if User.objects.filter(email__iexact=email).exists():
            return Response({"email": ["An account with this email exists. Sign in instead."], "code": "email_taken"}, status=409)
        try:
            with transaction.atomic():
                user = User(email=email, name=str(d.get("name") or "").strip()[:150], locale=locale_of(request))
                user.set_password(d["password"])
                user.save()
                if invite is not None:
                    tenant = join(invite, user).tenant
                    user.refresh_from_db()
                else:
                    tenant = new_workspace(user, str(d.get("workspace") or ""), str(d.get("timezone") or ""))
                if not user.email_verified_at:
                    send_verify(user)
        except IntegrityError:
            return Response({"email": ["An account with this email exists. Sign in instead."], "code": "email_taken"}, status=409)
        return signed_in(request, user, tenant, status.HTTP_201_CREATED)


class LoginView(_Public):
    @extend_schema(request=inline_serializer("LoginInput", {
        "email": serializers.EmailField(), "password": serializers.CharField()}), responses=Session)
    def post(self, request):
        email = norm_email(request.data.get("email"))
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user is None or not user.check_password(str(request.data.get("password") or "")):
            if user is None:  # spend the same time as a real check
                User(password="pbkdf2_sha256$1$x$x").check_password("x")
            return Response({"detail": "Wrong email or password.", "code": "bad_credentials"}, status=401)
        return signed_in(request, user)


class VerifyEmailView(_Public):
    @extend_schema(request=inline_serializer("TokenInput", {"token": serializers.CharField()}), responses=Ok)
    def post(self, request):
        row = codes.use_link(P.VERIFY_EMAIL, str(request.data.get("token") or ""))
        if row is None or row.user is None or row.user.email != row.target:
            return Response({"detail": "This link has expired or was already used.", "code": "bad_link"}, status=400)
        User.objects.filter(id=row.user_id).update(email_verified_at=timezone.now())
        return Response({"ok": True})


class ResendVerifyView(APIView):
    permission_classes = [IsStudioUser]
    throttle_classes = [AuthThrottle]

    @extend_schema(request=None, responses=Ok)
    def post(self, request):
        user = request.user.user
        if user.email and not user.email_verified_at:
            if codes.recent_sends(P.VERIFY_EMAIL, user.email, 10) >= 3:
                return Response({"detail": "Several emails were sent already. Check your inbox and spam.",
                                 "code": "too_many"}, status=429)
            send_verify(user)
        return Response({"ok": True})


class ForgotPasswordView(_Public):
    @extend_schema(request=inline_serializer("EmailInput", {"email": serializers.EmailField()}), responses=Ok)
    def post(self, request):
        email = norm_email(request.data.get("email"))
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user and codes.recent_sends(P.RESET_PASSWORD, user.email, 60) < 5:
            raw = codes.issue_link(P.RESET_PASSWORD, user.email, user)
            messaging.send_email("reset_password", user.email, messaging.app_url(f"/auth/reset?token={raw}"), user.locale)
        return Response({"ok": True})


class ResetPasswordView(_Public):
    @extend_schema(request=inline_serializer("ResetInput", {
        "token": serializers.CharField(), "password": serializers.CharField()}), responses=Session)
    def post(self, request):
        check_password_strength(request.data.get("password"))
        row = codes.use_link(P.RESET_PASSWORD, str(request.data.get("token") or ""))
        if row is None or row.user is None:
            return Response({"detail": "This link has expired or was already used.", "code": "bad_link"}, status=400)
        user = row.user
        user.set_password(request.data["password"])
        user.email_verified_at = user.email_verified_at or timezone.now()  # they read the email
        user.save(update_fields=["password", "email_verified_at"])
        tokens.revoke_all(user)  # sign out everywhere else
        return signed_in(request, user)


# ---------------------------------------------------------------- magic link
class MagicLinkView(_Public):
    @extend_schema(request=inline_serializer("MagicInput", {"email": serializers.EmailField()}), responses=Ok)
    def post(self, request):
        email = norm_email(request.data.get("email"))
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user and codes.recent_sends(P.MAGIC_LINK, user.email, 60) < 5:
            raw = codes.issue_link(P.MAGIC_LINK, user.email, user)
            messaging.send_email("magic_link", user.email, messaging.app_url(f"/auth/magic?token={raw}"), user.locale)
        return Response({"ok": True})


class MagicLinkVerifyView(_Public):
    @extend_schema(request=inline_serializer("MagicVerify", {"token": serializers.CharField()}), responses=Session)
    def post(self, request):
        row = codes.use_link(P.MAGIC_LINK, str(request.data.get("token") or ""))
        if row is None or row.user is None or not row.user.is_active:
            return Response({"detail": "This link has expired or was already used.", "code": "bad_link"}, status=400)
        user = row.user
        if not user.email_verified_at and user.email == row.target:
            user.email_verified_at = timezone.now()
            user.save(update_fields=["email_verified_at"])
        return signed_in(request, user)


# ---------------------------------------------------------------- phone
class PhoneStartView(_Public):
    @extend_schema(request=inline_serializer("PhoneStart", {
        "phone": serializers.CharField(), "locale": serializers.ChoiceField(choices=["en", "ar"], required=False)}),
        responses=Ok)
    def post(self, request):
        phone = norm_phone(request.data.get("phone"))
        if codes.recent_sends(P.PHONE, phone, 1) >= 1 or codes.recent_sends(P.PHONE, phone, 60) >= 5:
            return Response({"detail": "Wait a minute before asking for another code.", "code": "too_many"}, status=429)
        exists = User.objects.filter(phone=phone, is_active=True).exists()
        if not exists and not settings.STUDIO_SIGNUP:
            return Response({"ok": True})  # invite-only: don't create accounts, don't say why
        code = codes.issue_phone_code(phone)
        messaging.send_phone_code(phone, code, locale_of(request))
        return Response({"ok": True})


class PhoneVerifyView(_Public):
    @extend_schema(request=inline_serializer("PhoneVerify", {
        "phone": serializers.CharField(), "code": serializers.CharField(),
        "name": serializers.CharField(required=False), "workspace": serializers.CharField(required=False),
        "timezone": serializers.CharField(required=False),
        "locale": serializers.ChoiceField(choices=["en", "ar"], required=False)}), responses=Session)
    def post(self, request):
        phone = norm_phone(request.data.get("phone"))
        if not codes.check_phone_code(phone, str(request.data.get("code") or "")):
            return Response({"detail": "Wrong or expired code.", "code": "bad_code"}, status=400)
        user = User.objects.filter(phone=phone).first()
        if user is not None and not user.is_active:
            return Response({"detail": "This account is disabled.", "code": "disabled"}, status=403)
        if user is None:
            with transaction.atomic():
                user = User.objects.create(phone=phone, phone_verified_at=timezone.now(),
                                           name=str(request.data.get("name") or "").strip()[:150],
                                           locale=locale_of(request))
                tenant = new_workspace(user, str(request.data.get("workspace") or ""), str(request.data.get("timezone") or ""))
            return signed_in(request, user, tenant, status.HTTP_201_CREATED)
        if not user.phone_verified_at:
            User.objects.filter(id=user.id).update(phone_verified_at=timezone.now())
        return signed_in(request, user)


# ---------------------------------------------------------------- Google
def _google_state(next_path: str) -> str:
    return signing.dumps({"n": secrets.token_urlsafe(8), "next": next_path}, salt="studio.google")


class GoogleStartView(_Public):
    @extend_schema(request=None, responses=inline_serializer("GoogleStart", {"authorize_url": serializers.URLField()}))
    def get(self, request):
        if not settings.GOOGLE_LOGIN_CLIENT_ID:
            return Response({"detail": "Google sign-in isn't set up on this server."}, status=503)
        nxt = request.query_params.get("next") or "/"
        params = {
            "client_id": settings.GOOGLE_LOGIN_CLIENT_ID, "redirect_uri": settings.GOOGLE_LOGIN_REDIRECT_URI,
            "response_type": "code", "scope": "openid email profile", "prompt": "select_account",
            "state": _google_state(nxt if nxt.startswith("/") and not nxt.startswith("//") else "/"),
        }
        return Response({"authorize_url": f"{GOOGLE_AUTH}?{urlencode(params)}"})


class GoogleCallbackView(_Public):
    """Google redirects here. We sign the person in (or up) and send the
    browser back to the app with a 2-minute single-use hand-off code; the
    app trades it for tokens (no tokens in URLs)."""

    @extend_schema(exclude=True)
    def get(self, request):
        def back(**q):
            return HttpResponseRedirect(messaging.app_url("/auth/google?" + urlencode(q)))
        try:
            state = signing.loads(request.query_params.get("state", ""), salt="studio.google", max_age=900)
        except signing.BadSignature:
            return back(error="expired")
        if request.query_params.get("error") or not request.query_params.get("code"):
            return back(error="cancelled")
        try:
            tok = requests.post(GOOGLE_TOKEN, data={
                "code": request.query_params["code"], "client_id": settings.GOOGLE_LOGIN_CLIENT_ID,
                "client_secret": settings.GOOGLE_LOGIN_CLIENT_SECRET, "redirect_uri": settings.GOOGLE_LOGIN_REDIRECT_URI,
                "grant_type": "authorization_code"}, timeout=15)
            tok.raise_for_status()
            info = requests.get(GOOGLE_USERINFO, headers={"Authorization": f"Bearer {tok.json()['access_token']}"},
                                timeout=15)
            info.raise_for_status()
            g = info.json()
            sub, email = str(g["sub"]), (g.get("email") or "").lower()
        except (requests.RequestException, KeyError, ValueError):
            return back(error="google_failed")
        user = User.objects.filter(google_sub=sub).first()
        created = False
        if user is None and email and g.get("email_verified"):
            user = User.objects.filter(email__iexact=email).first()
            if user is not None:  # link Google to the existing account (same verified email)
                user.google_sub = sub
                user.email_verified_at = user.email_verified_at or timezone.now()
                user.save(update_fields=["google_sub", "email_verified_at"])
        if user is None:
            if not settings.STUDIO_SIGNUP:
                return back(error="signup_closed")
            if not email or not g.get("email_verified"):
                return back(error="no_email")
            with transaction.atomic():
                user = User.objects.create(email=email, email_verified_at=timezone.now(), google_sub=sub,
                                           name=(g.get("name") or "")[:150],
                                           locale="ar" if (g.get("locale") or "").startswith("ar") else "en")
                new_workspace(user, "")
            created = True
        if not user.is_active:
            return back(error="disabled")
        raw = codes.issue_link(P.LOGIN_HANDOFF, f"user:{user.id}", user)
        return back(code=raw, next=state.get("next", "/"), new="1" if created else "0")


class HandoffView(_Public):
    @extend_schema(request=inline_serializer("HandoffInput", {"code": serializers.CharField()}), responses=Session)
    def post(self, request):
        row = codes.use_link(P.LOGIN_HANDOFF, str(request.data.get("code") or ""))
        if row is None or row.user is None or not row.user.is_active:
            return Response({"detail": "Sign-in expired. Try again.", "code": "bad_link"}, status=400)
        return signed_in(request, row.user)


# ---------------------------------------------------------------- session
class RefreshView(_Public):
    throttle_classes = [SessionThrottle]

    @extend_schema(request=None, responses=Session)
    def post(self, request):
        require_csrf_header(request)
        raw = request.COOKIES.get(settings.STUDIO_REFRESH_COOKIE, "")
        try:
            user, tenant, new_raw = tokens.rotate(raw, request.META.get("HTTP_USER_AGENT", ""))
        except tokens.RefreshError as exc:
            resp = Response({"detail": str(exc), "code": "signed_out"}, status=401)
            resp.delete_cookie(settings.STUDIO_REFRESH_COOKIE, path="/api/v1/auth/")
            return resp
        tenant = default_tenant(user, tenant)
        resp = Response({"access": tokens.access_token(user, tenant), "me": me_data(user, tenant)})
        set_refresh_cookie(resp, new_raw)
        return resp


class LogoutView(_Public):
    throttle_classes = [SessionThrottle]

    @extend_schema(request=None, responses=Ok)
    def post(self, request):
        require_csrf_header(request)
        tokens.revoke_family(request.COOKIES.get(settings.STUDIO_REFRESH_COOKIE, ""))
        resp = Response({"ok": True})
        resp.delete_cookie(settings.STUDIO_REFRESH_COOKIE, path="/api/v1/auth/")
        return resp


class MeView(APIView):
    permission_classes = [IsStudioUser]

    @extend_schema(responses=Me)
    def get(self, request):
        return Response(me_data(request.user.user, request.user.tenant))

    @extend_schema(request=inline_serializer("MeUpdate", {
        "name": serializers.CharField(required=False),
        "locale": serializers.ChoiceField(choices=["en", "ar"], required=False),
        "email_prefs": serializers.DictField(child=serializers.BooleanField(), required=False)}), responses=Me)
    def patch(self, request):
        user = request.user.user
        if "name" in request.data:
            user.name = str(request.data["name"] or "").strip()[:150]
        if request.data.get("locale") in ("en", "ar"):
            user.locale = request.data["locale"]
        prefs = request.data.get("email_prefs")
        if isinstance(prefs, dict):
            user.email_prefs = {**(user.email_prefs or {}),
                                **{k: bool(v) for k, v in prefs.items() if k in ("problems", "approvals", "plan")}}
        user.save(update_fields=["name", "locale", "email_prefs"])
        return Response(me_data(user, request.user.tenant))


class ChangePasswordView(APIView):
    permission_classes = [IsStudioUser]
    throttle_classes = [AuthThrottle]

    @extend_schema(request=inline_serializer("PasswordChange", {
        "current": serializers.CharField(required=False), "password": serializers.CharField()}), responses=Session)
    def post(self, request):
        user = request.user.user
        if user.password and not user.check_password(str(request.data.get("current") or "")):
            return Response({"current": ["That's not your current password."]}, status=400)
        check_password_strength(request.data.get("password"))
        user.set_password(request.data["password"])
        user.save(update_fields=["password"])
        tokens.revoke_all(user)
        return signed_in(request, user, request.user.tenant)


class SwitchWorkspaceView(APIView):
    permission_classes = [IsStudioUser]

    @extend_schema(request=inline_serializer("SwitchInput", {"workspace": serializers.CharField()}), responses=Session)
    def post(self, request):
        user = request.user.user
        m = Membership.objects.select_related("tenant").filter(
            user=user, tenant__external_id=str(request.data.get("workspace") or ""), tenant__is_active=True).first()
        if m is None:
            return Response({"detail": "Not found."}, status=404)
        return signed_in(request, user, m.tenant)


class WorkspacesView(APIView):
    permission_classes = [IsStudioUser]

    @extend_schema(request=inline_serializer("WorkspaceCreate", {
        "name": serializers.CharField(), "timezone": serializers.CharField(required=False)}),
        responses={201: Session})
    def post(self, request):
        name = str(request.data.get("name") or "").strip()
        if not name:
            return Response({"name": ["Give the workspace a name."]}, status=400)
        user = request.user.user
        if Membership.objects.filter(user=user, role=Membership.Role.OWNER).count() >= 10:
            return Response({"detail": "You can own up to 10 workspaces."}, status=400)
        tenant = new_workspace(user, name, str(request.data.get("timezone") or ""))
        return signed_in(request, user, tenant, status.HTTP_201_CREATED)
