"""Mint an Orqelo-style JWT for local development (DEBUG only)."""

import time

import jwt
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Print a JWT like the ones Orqelo issues. Only works with DJANGO_DEBUG=true."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", default="dev-tenant")
        parser.add_argument("--user", default="dev-user")
        parser.add_argument("--name", default="Dev Tenant")
        parser.add_argument("--hours", type=int, default=12)
        parser.add_argument("--user-name", default="", help="display name (user_name claim)")
        parser.add_argument("--perms", default=None,
                            help='comma-separated, e.g. "social_studio:read,social_studio:write"; '
                                 "omit to send no perms claim (everyone can approve)")

    def handle(self, *args, tenant, user, name, hours, user_name, perms, **opts):
        if not settings.DEBUG:
            raise CommandError("dev_token only runs with DJANGO_DEBUG=true.")
        cfg = settings.ORQELO_JWT
        claims = {
            "sub": user, "tid": tenant, "name": name,
            "iss": cfg["ISSUER"], "aud": cfg["AUDIENCE"],
            "exp": int(time.time()) + hours * 3600,
        }
        if user_name:
            claims["user_name"] = user_name
        if perms is not None:
            claims["perms"] = [p.strip() for p in perms.split(",") if p.strip()]
        self.stdout.write(jwt.encode(claims, cfg["KEY"], algorithm=cfg["ALGORITHM"]))
