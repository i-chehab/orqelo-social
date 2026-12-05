"""Emails and phone codes. Sending happens in a worker, after the database
change commits; a failure is logged, never shown as a different answer to
the person (so the API can't be used to probe who has an account)."""

import logging

import requests
from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string

log = logging.getLogger(__name__)

# Subjects and text, EN/AR. {app} is the product name.
EMAILS = {
    "verify_email": {
        "en": ("Confirm your email for {app}", "Confirm your email address to finish setting up {app}.", "Confirm email"),
        "ar": ("أكّد بريدك الإلكتروني في {app}", "أكّد عنوان بريدك الإلكتروني لإكمال إعداد {app}.", "تأكيد البريد"),
    },
    "reset_password": {
        "en": ("Reset your {app} password", "Someone asked to reset your {app} password. If it was you, choose a new one. The link works for 1 hour.", "Choose a new password"),
        "ar": ("إعادة تعيين كلمة المرور في {app}", "طلب أحدهم إعادة تعيين كلمة مرورك في {app}. إن كنت أنت، اختر كلمة جديدة. الرابط صالح لساعة.", "اختيار كلمة مرور جديدة"),
    },
    "magic_link": {
        "en": ("Your {app} sign-in link", "Use this link to sign in to {app}. It works once, for 15 minutes.", "Sign in"),
        "ar": ("رابط الدخول إلى {app}", "استخدم هذا الرابط للدخول إلى {app}. يعمل مرة واحدة لمدة 15 دقيقة.", "تسجيل الدخول"),
    },
    "invite": {
        "en": ("{inviter} invited you to {workspace} on {app}", "{inviter} invited you to work on {workspace} in {app}.", "Accept the invitation"),
        "ar": ("{inviter} دعاك إلى {workspace} في {app}", "دعاك {inviter} للعمل على {workspace} في {app}.", "قبول الدعوة"),
    },
}
FOOTER = {
    "en": "If you didn't ask for this, you can ignore this email.",
    "ar": "إن لم تطلب هذا، يمكنك تجاهل هذه الرسالة.",
}
SMS = {
    "en": "{code} is your {app} code. It expires in 10 minutes. Don't share it.",
    "ar": "{code} هو رمزك في {app}. ينتهي خلال 10 دقائق. لا تشاركه مع أحد.",
}


def app_url(path: str) -> str:
    return settings.STUDIO_APP_URL.rstrip("/") + path


def send_email(kind: str, to: str, link: str, locale: str = "en", **fmt) -> None:
    transaction.on_commit(lambda: deliver_email.delay(kind, to, link, locale if locale in ("en", "ar") else "en", fmt))


@shared_task(autoretry_for=(Exception,), retry_backoff=30, max_retries=5)
def deliver_email(kind: str, to: str, link: str, locale: str, fmt: dict) -> None:
    subject, body, button = (s.format(app=settings.STUDIO_APP_NAME, **fmt) for s in EMAILS[kind][locale])
    ctx = {"subject": subject, "body": body, "button": button, "link": link, "footer": FOOTER[locale],
           "rtl": locale == "ar", "app": settings.STUDIO_APP_NAME}
    text = f"{body}\n\n{button}: {link}\n\n{FOOTER[locale]}\n"
    msg = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [to])
    msg.attach_alternative(render_to_string("identity/email.html", ctx), "text/html")
    msg.send()


def send_phone_code(phone: str, code: str, locale: str = "en") -> None:
    transaction.on_commit(lambda: deliver_phone_code.delay(phone, code, locale if locale in ("en", "ar") else "en"))


@shared_task(autoretry_for=(requests.RequestException,), retry_backoff=5, max_retries=3)
def deliver_phone_code(phone: str, code: str, locale: str) -> None:
    channel = settings.OTP_CHANNEL
    if channel == "console":
        log.warning("Phone code for %s: %s (OTP_CHANNEL=console, dev only)", phone, code)
        return
    if channel == "twilio_sms":
        # Twilio Messages API (form-encoded, HTTP Basic with Account SID + Auth Token).
        sid = settings.TWILIO_ACCOUNT_SID
        data = {"To": phone, "Body": SMS[locale].format(code=code, app=settings.STUDIO_APP_NAME)}
        if settings.TWILIO_MESSAGING_SERVICE_SID:
            data["MessagingServiceSid"] = settings.TWILIO_MESSAGING_SERVICE_SID
        else:
            data["From"] = settings.TWILIO_FROM
        resp = requests.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                             data=data, auth=(sid, settings.TWILIO_AUTH_TOKEN), timeout=15)
    elif channel == "whatsapp":
        # WhatsApp Cloud API, an approved authentication template with a
        # copy-code button: the code goes in the body and the button parameter.
        resp = requests.post(
            f"https://graph.facebook.com/{settings.META_GRAPH_VERSION}/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages",
            headers={"Authorization": f"Bearer {settings.WHATSAPP_TOKEN}"},
            json={"messaging_product": "whatsapp", "to": phone.lstrip("+"), "type": "template",
                  "template": {"name": settings.WHATSAPP_OTP_TEMPLATE,
                               "language": {"code": settings.WHATSAPP_OTP_LANGUAGES.get(locale, "en")},
                               "components": [
                                   {"type": "body", "parameters": [{"type": "text", "text": code}]},
                                   {"type": "button", "sub_type": "url", "index": "0",
                                    "parameters": [{"type": "text", "text": code}]},
                               ]}},
            timeout=15)
    else:
        log.error("Unknown OTP_CHANNEL %r; code not sent", channel)
        return
    if resp.status_code >= 500:
        raise requests.RequestException(f"{channel} {resp.status_code}")
    if resp.status_code >= 400:
        log.error("Phone code to %s via %s failed: %s %s", phone[:5] + "…", channel, resp.status_code, resp.text[:300])
