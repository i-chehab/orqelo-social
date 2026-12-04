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

    def handle(self, *args, tenant, user, name, hours, **opts):
        if not settings.DEBUG:
            raise CommandError("dev_token only runs with DJANGO_DEBUG=true.")
        cfg = settings.ORQELO_JWT
        claims = {
            "sub": user, "tid": tenant, "name": name,
            "iss": cfg["ISSUER"], "aud": cfg["AUDIENCE"],
            "exp": int(time.time()) + hours * 3600,
        }
        self.stdout.write(jwt.encode(claims, cfg["KEY"], algorithm=cfg["ALGORITHM"]))
