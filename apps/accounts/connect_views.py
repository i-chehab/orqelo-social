import logging
from urllib.parse import urlencode, urlparse, urlunparse, parse_qsl

from django.conf import settings
from django.core import signing
from django.http import HttpResponse, HttpResponseRedirect
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from . import oauth_meta

log = logging.getLogger(__name__)


class MetaConnectStart(APIView):
    """Returns the Facebook dialog URL. Orqelo redirects the browser to it."""

    class Input(serializers.Serializer):
        return_url = serializers.URLField()

    @extend_schema(
        request=Input,
        responses=inline_serializer("MetaConnectStart", {"authorize_url": serializers.URLField()}),
    )
    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        return_url = data.validated_data["return_url"]
        if not oauth_meta.is_allowed_return_url(return_url):
            return Response({"return_url": ["Host not allowed."]}, status=400)
        if not settings.META_APP_ID or not settings.META_APP_SECRET:
            return Response({"detail": "Meta app is not configured."}, status=503)
        url = oauth_meta.build_authorize_url(request.user.tenant, request.user.user_id, return_url)
        return Response({"authorize_url": url})


def _with_query(url: str, **params) -> str:
    parts = urlparse(url)
    query = dict(parse_qsl(parts.query))
    query.update(params)
    return urlunparse(parts._replace(query=urlencode(query)))


def meta_callback(request):
    """Public endpoint Meta redirects to. No JWT: trust comes from the signed state."""
    try:
        state = oauth_meta.read_state(request.GET.get("state", ""))
    except signing.SignatureExpired:
        return HttpResponse("This connect link expired. Start again from Orqelo.", status=400)
    except signing.BadSignature:
        return HttpResponse("Invalid connect request.", status=400)

    return_url = state["ret"]
    if not oauth_meta.is_allowed_return_url(return_url):  # allowlist may have changed
        return HttpResponse("Invalid return URL.", status=400)

    if request.GET.get("error"):
        reason = request.GET.get("error_reason") or request.GET.get("error")
        return HttpResponseRedirect(_with_query(return_url, meta="error", reason=reason))

    code = request.GET.get("code")
    if not code:
        return HttpResponseRedirect(_with_query(return_url, meta="error", reason="missing_code"))

    try:
        count = oauth_meta.complete_connect(state, code)
    except oauth_meta.ConnectError as exc:
        log.warning("Meta connect failed for tenant %s: %s", state.get("tid"), exc,
                    exc_info=exc.__cause__)
        return HttpResponseRedirect(_with_query(return_url, meta="error", reason=str(exc)))
    return HttpResponseRedirect(_with_query(return_url, meta="connected", count=count))
