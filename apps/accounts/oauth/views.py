import logging
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from django.core import signing
from django.http import Http404, HttpResponse, HttpResponseRedirect
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tenants.throttles import ConnectThrottle, TenantThrottle

from . import PROVIDERS
from .common import ConnectError, is_allowed_return_url, read_state

log = logging.getLogger(__name__)


def _provider(name: str):
    try:
        return PROVIDERS[name]
    except KeyError:
        raise Http404("Unknown provider")


class ConnectStart(APIView):
    """Returns the provider's consent URL. Orqelo redirects the browser to it."""

    throttle_classes = [TenantThrottle, ConnectThrottle]

    class Input(serializers.Serializer):
        return_url = serializers.URLField()

    @extend_schema(
        parameters=[OpenApiParameter("provider", str, OpenApiParameter.PATH,
                                     enum=sorted(PROVIDERS))],
        request=Input,
        responses=inline_serializer("ConnectStart", {"authorize_url": serializers.URLField()}),
    )
    def post(self, request, provider):
        from apps.tenants.auth import require
        require(request.user, "accounts")
        module = _provider(provider)
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        return_url = data.validated_data["return_url"]
        if not is_allowed_return_url(return_url):
            return Response({"return_url": ["Host not allowed."]}, status=400)
        if not module.is_configured():
            return Response({"detail": f"{provider} app is not configured."}, status=503)
        url = module.build_authorize_url(request.user.tenant, request.user.user_id, return_url)
        return Response({"authorize_url": url})


def _with_query(url: str, **params) -> str:
    parts = urlparse(url)
    query = dict(parse_qsl(parts.query))
    query.update(params)
    return urlunparse(parts._replace(query=urlencode(query)))


def oauth_callback(request, provider):
    """Public endpoint the provider redirects to. Trust comes from the signed state."""
    module = _provider(provider)
    try:
        state = read_state(provider, request.GET.get("state", ""))
    except signing.SignatureExpired:
        return HttpResponse("This connect link expired. Start again from Orqelo.", status=400)
    except signing.BadSignature:
        return HttpResponse("Invalid connect request.", status=400)

    return_url = state["ret"]
    if not is_allowed_return_url(return_url):  # allowlist may have changed
        return HttpResponse("Invalid return URL.", status=400)

    def back(**params):
        return HttpResponseRedirect(_with_query(return_url, **{provider: params.pop("result")},
                                                **params))

    if request.GET.get("error"):
        reason = request.GET.get("error_reason") or request.GET.get("error")
        return back(result="error", reason=reason)
    code = request.GET.get("code")
    if not code:
        return back(result="error", reason="missing_code")

    state["_raw"] = request.GET.get("state", "")  # PKCE providers look up their verifier by it
    try:
        count = module.complete_connect(state, code)
    except ConnectError as exc:
        log.warning("%s connect failed for tenant %s: %s", provider, state.get("tid"), exc,
                    exc_info=exc.__cause__)
        return back(result="error", reason=str(exc))
    if state.get("skipped"):
        if not count:
            return back(result="error", reason="account_limit", skipped=state["skipped"])
        return back(result="connected", count=count, skipped=state["skipped"])
    return back(result="connected", count=count)
