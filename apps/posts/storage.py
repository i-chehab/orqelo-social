import mimetypes
import uuid

import boto3
from botocore.config import Config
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
        # SigV4 everywhere, including presigned URLs (boto3 would otherwise
        # presign with the old V2 scheme, which signs neither type nor size).
        config=Config(signature_version="s3v4"),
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


# ------------------------------------------------------- direct uploads
def new_key(tenant_external_id: str, content_type: str) -> str:
    ext = mimetypes.guess_extension(content_type) or ""
    return f"{tenant_external_id}/{uuid.uuid4().hex}{ext}"


def presigned_put(key: str, content_type: str, size: int, expires: int = 3600) -> str:
    """A URL the browser PUTs the file to, straight into the bucket. Content-Type
    and Content-Length are part of the signature, so the browser can't send a
    different type or a bigger file with it."""
    return _client().generate_presigned_url(
        "put_object",
        Params={"Bucket": settings.S3["BUCKET"], "Key": key, "ContentType": content_type, "ContentLength": size},
        ExpiresIn=expires,
    )


def presigned_get(key: str, filename: str, expires: int = 900) -> str:
    """A short-lived download link for a private object (e.g. an export)."""
    return _client().generate_presigned_url("get_object", Params={
        "Bucket": settings.S3["BUCKET"], "Key": key,
        "ResponseContentDisposition": f'attachment; filename="{filename}"',
    }, ExpiresIn=expires)


def head(key: str) -> dict | None:
    try:
        return _client().head_object(Bucket=settings.S3["BUCKET"], Key=key)
    except Exception:
        return None


def public_url(key: str) -> str:
    return f"{settings.S3['PUBLIC_BASE_URL'].rstrip('/')}/{key}"


class RangeReader:
    """A read-only, seekable file over an object, fetching only the byte ranges
    asked for (so probing a 1 GB video reads a few KB, wherever its moov is)."""

    CHUNK = 64 * 1024

    def __init__(self, key: str, size: int):
        self.key, self.size, self.pos = key, size, 0
        self._cache: dict[int, bytes] = {}
        self._client = _client()

    def seek(self, offset: int, whence: int = 0) -> int:
        self.pos = offset if whence == 0 else self.pos + offset if whence == 1 else self.size + offset
        return self.pos

    def tell(self) -> int:
        return self.pos

    def _chunk(self, i: int) -> bytes:
        if i not in self._cache:
            if len(self._cache) > 256:  # keep memory bounded (~16 MB)
                self._cache.clear()
            start = i * self.CHUNK
            end = min(start + self.CHUNK, self.size) - 1
            self._cache[i] = self._client.get_object(
                Bucket=settings.S3["BUCKET"], Key=self.key, Range=f"bytes={start}-{end}")["Body"].read()
        return self._cache[i]

    def read(self, n: int = -1) -> bytes:
        if self.pos >= self.size:
            return b""
        end = self.size if n is None or n < 0 else min(self.size, self.pos + n)
        out = bytearray()
        while self.pos < end:
            i, off = divmod(self.pos, self.CHUNK)
            data = self._chunk(i)[off:off + (end - self.pos)]
            if not data:
                break
            out += data
            self.pos += len(data)
        return bytes(out)
