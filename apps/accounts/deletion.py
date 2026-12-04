"""Meta's Data Deletion Request callback.

When someone removes the app in their Facebook settings and asks for their data
to be deleted, Meta POSTs a `signed_request` here. We verify it with the app
secret, delete every account that person connected (any tenant), and answer
with a status URL and a confirmation code, as Meta requires.

Set the callback in the Meta App Dashboard to
    https://<this service>/oauth/meta/data-deletion
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.html import escape
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import DataDeletionRequest, SocialAccount

log = logging.getLogger(__name__)


class BadSignedRequest(Exception):
    pass


def _b64url(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def parse_signed_request(signed_request: str, secret: str) -> dict:
    try:
        encoded_sig, payload = signed_request.split(".", 1)
        sig = _b64url(encoded_sig)
        data = json.loads(_b64url(payload))
    except (ValueError, TypeError) as exc:
        raise BadSignedRequest("malformed") from exc
    if str(data.get("algorithm", "")).upper() != "HMAC-SHA256":
        raise BadSignedRequest("algorithm")
    expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected):
        raise BadSignedRequest("signature")
    if not data.get("user_id"):
        raise BadSignedRequest("user_id")
    return data


@csrf_exempt
@require_POST
def meta_data_deletion(request):
    if not settings.META_APP_SECRET:
        return JsonResponse({"error": "not configured"}, status=503)
    try:
        data = parse_signed_request(request.POST.get("signed_request", ""), settings.META_APP_SECRET)
    except BadSignedRequest as exc:
        log.warning("Rejected Meta data-deletion request: %s", exc)
        return JsonResponse({"error": "invalid signed_request"}, status=400)

    user_id = str(data["user_id"])
    with transaction.atomic():
        accounts = list(SocialAccount.objects.select_related("tenant")
                        .filter(extra__fb_user_id=user_id))
        for account in accounts:
            _notify_removed(account)
            account.delete()
        req = DataDeletionRequest.objects.create(
            code=secrets.token_hex(8), platform="meta",
            user_hash=hashlib.sha256(user_id.encode()).hexdigest(),
            accounts_deleted=len(accounts), completed_at=timezone.now(),
        )
    log.info("Meta data deletion %s: removed %s accounts", req.code, len(accounts))
    url = request.build_absolute_uri(f"/oauth/meta/data-deletion/{req.code}")
    return JsonResponse({"url": url, "confirmation_code": req.code})


@require_GET
def meta_data_deletion_status(request, code: str):
    req = get_object_or_404(DataDeletionRequest, code=code)
    state = (f"Completed on {req.completed_at:%Y-%m-%d %H:%M} UTC."
             if req.completed_at else "In progress.")
    html = (
        "<!doctype html><meta charset=utf-8><title>Data deletion status</title>"
        "<body style='font-family:system-ui;max-width:40rem;margin:3rem auto;padding:0 1rem'>"
        f"<h1>Data deletion request</h1><p>Confirmation code: <b>{escape(req.code)}</b></p>"
        f"<p>{escape(state)} The connected accounts, their access tokens and the posting "
        "records for those accounts were deleted from this service.</p></body>"
    )
    return HttpResponse(html)


def _notify_removed(account: SocialAccount) -> None:
    from apps.events import webhooks

    try:
        webhooks.emit(account.tenant, webhooks.ACCOUNT_REMOVED,
                      {**webhooks.account_data(account), "reason": "platform_data_deletion"})
    except Exception:
        log.exception("Could not record account.removed for account %s", account.id)
