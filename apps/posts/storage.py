import mimetypes
import uuid

import boto3
from django.conf import settings

ALLOWED_TYPES = {
    "image/jpeg": "image",
    "image/png": "image",
    "video/mp4": "video",
    "video/quicktime": "video",
}
MAX_BYTES = {"image": 8 * 1024 * 1024, "video": 1024 * 1024 * 1024}


def _client():
    cfg = settings.S3
    return boto3.client(
        "s3",
        endpoint_url=cfg["ENDPOINT_URL"],
        aws_access_key_id=cfg["ACCESS_KEY"],
        aws_secret_access_key=cfg["SECRET_KEY"],
        region_name=cfg.get("REGION") or None,
    )


def upload(tenant_external_id: str, fileobj, content_type: str) -> tuple[str, str]:
    """Upload and return (storage_key, public_url)."""
    ext = mimetypes.guess_extension(content_type) or ""
    key = f"{tenant_external_id}/{uuid.uuid4().hex}{ext}"
    _client().upload_fileobj(
        fileobj, settings.S3["BUCKET"], key, ExtraArgs={"ContentType": content_type}
    )
    return key, f"{settings.S3['PUBLIC_BASE_URL'].rstrip('/')}/{key}"


def upload_private(key: str, fileobj, content_type: str) -> tuple[str, str]:
    """Upload under an exact key (e.g. a report). Returns (key, url); the URL
    isn't meant to be shared: such files are downloaded through the API."""
    _client().upload_fileobj(fileobj, settings.S3["BUCKET"], key, ExtraArgs={"ContentType": content_type})
    return key, f"{settings.S3['PUBLIC_BASE_URL'].rstrip('/')}/{key}"


def delete(key: str) -> None:
    _client().delete_object(Bucket=settings.S3["BUCKET"], Key=key)


def read_bytes(key: str, first: int | None = None, last: int | None = None) -> bytes:
    """Read an object, or the inclusive byte range [first, last] of it."""
    kwargs = {"Bucket": settings.S3["BUCKET"], "Key": key}
    if first is not None:
        kwargs["Range"] = f"bytes={first}-{last}"
    return _client().get_object(**kwargs)["Body"].read()


def open_stream(key: str, first: int = 0):
    """Stream an object from byte `first` to the end, without loading it in memory."""
    kwargs = {"Bucket": settings.S3["BUCKET"], "Key": key}
    if first:
        kwargs["Range"] = f"bytes={first}-"
    return _client().get_object(**kwargs)["Body"]
