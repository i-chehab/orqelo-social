import time

import jwt
import pytest
from django.conf import settings
from rest_framework.test import APIClient

from apps.accounts.models import Platform, SocialAccount
from apps.posts.models import MediaAsset
from apps.tenants.models import Tenant


def make_token(tenant_id="t1", user_id="u1", **overrides):
    cfg = settings.ORQELO_JWT
    claims = {
        "sub": user_id,
        "tid": tenant_id,
        "iss": cfg["ISSUER"],
        "aud": cfg["AUDIENCE"],
        "exp": int(time.time()) + 600,
        **overrides,
    }
    return jwt.encode(claims, cfg["KEY"], algorithm=cfg["ALGORITHM"])


@pytest.fixture
def api():
    def _client(tenant_id="t1"):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {make_token(tenant_id)}")
        return c

    return _client


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(external_id="t1", name="Acme")


@pytest.fixture
def ig_account(tenant):
    return SocialAccount.objects.create(
        tenant=tenant,
        platform=Platform.INSTAGRAM,
        external_id="17841400000000000",
        display_name="acme",
        access_token="IG-TOKEN",
    )


@pytest.fixture
def li_account(tenant):
    return SocialAccount.objects.create(
        tenant=tenant, platform=Platform.LINKEDIN, external_id="urn:li:person:abc",
        display_name="Ibrahim", access_token="LI-TOKEN",
    )


@pytest.fixture
def stub_account(tenant):
    """An account on a platform whose adapter isn't implemented yet."""
    return SocialAccount.objects.create(
        tenant=tenant, platform=Platform.TIKTOK, external_id="tt1", access_token="TT"
    )


@pytest.fixture
def image(tenant):
    return MediaAsset.objects.create(
        tenant=tenant, kind="image", storage_key="t1/a.jpg",
        public_url="https://cdn.example.com/t1/a.jpg", mime_type="image/jpeg",
    )


@pytest.fixture
def video(tenant):
    return MediaAsset.objects.create(
        tenant=tenant, kind="video", storage_key="t1/v.mp4",
        public_url="https://cdn.example.com/t1/v.mp4", mime_type="video/mp4",
    )


@pytest.fixture(autouse=True)
def _clear_cache():
    """Rate-limit counters live in the cache; start each test clean."""
    from django.core.cache import cache
    cache.clear()
    yield
