"""Upload type/size/duration come from the file's bytes. Fixtures are built by
hand so CI needs neither ffmpeg nor Pillow."""
import io
import struct
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.posts.models import MediaAsset
from apps.posts.probe import sniff


def box(typ: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + typ + payload


def jpeg(w, h, orientation=None, progressive=False):
    out = b"\xff\xd8"
    out += b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0" + b"\x01\x01\0\0\x01\0\x01\0\0"
    if orientation:
        tiff = b"MM\0*" + struct.pack(">I", 8) + struct.pack(">H", 1)
        tiff += struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0) + struct.pack(">I", 0)
        payload = b"Exif\0\0" + tiff
        out += b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    sof = b"\x08" + struct.pack(">HH", h, w) + b"\x03" + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    out += (b"\xff\xc2" if progressive else b"\xff\xc0") + struct.pack(">H", len(sof) + 2) + sof
    return out + b"\xff\xd9"


def png(w, h):
    ihdr = struct.pack(">II", w, h) + b"\x08\x02\0\0\0"
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\0\0\0\0"


def mp4(w, h, seconds, brand=b"isom", rotate=False, moov_last=False, timescale=1000):
    mvhd = box(b"mvhd", b"\0\0\0\0" + b"\0" * 8 + struct.pack(">II", timescale, int(seconds * timescale)) + b"\0" * 80)
    matrix = (0, 0x10000, 0, -0x10000, 0, 0, 0, 0, 0x40000000) if rotate else \
             (0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
    tkhd = box(b"tkhd", b"\0\0\0\x03" + b"\0" * 20 + b"\0" * 16 + struct.pack(">9i", *matrix)
               + struct.pack(">II", w << 16, h << 16))
    hdlr = box(b"hdlr", b"\0" * 8 + b"vide" + b"\0" * 12 + b"\0")
    sound = box(b"trak", box(b"tkhd", b"\0\0\0\x03" + b"\0" * 76 + struct.pack(">II", 0, 0))
                + box(b"mdia", box(b"hdlr", b"\0" * 8 + b"soun" + b"\0" * 13)))
    moov = box(b"moov", mvhd + sound + box(b"trak", tkhd + box(b"mdia", hdlr)))
    ftyp = box(b"ftyp", brand + b"\0\0\0\0" + brand)
    mdat = box(b"mdat", b"\0" * 64)
    return ftyp + (mdat + moov if moov_last else moov + mdat)


def probe(data):
    return sniff(io.BytesIO(data))


def test_images():
    assert (probe(jpeg(1080, 1350)).mime, probe(jpeg(1080, 1350)).width) == ("image/jpeg", 1080)
    p = probe(jpeg(1080, 1350, progressive=True))
    assert (p.width, p.height) == (1080, 1350)
    p = probe(jpeg(1080, 1350, orientation=6))  # phone photo turned 90°: shown 1350x1080
    assert (p.width, p.height) == (1350, 1080)
    p = probe(png(800, 600))
    assert (p.mime, p.width, p.height) == ("image/png", 800, 600)


def test_videos():
    p = probe(mp4(1280, 720, 4.5))
    assert (p.mime, p.width, p.height, p.duration_seconds) == ("video/mp4", 1280, 720, 4.5)
    p = probe(mp4(1920, 1080, 12, rotate=True, moov_last=True))  # portrait phone video
    assert (p.width, p.height, p.duration_seconds) == (1080, 1920, 12)
    assert probe(mp4(640, 360, 2, brand=b"qt  ")).mime == "video/quicktime"


def test_not_accepted():
    assert probe(b"GIF89a....").mime is None
    assert probe(b"<html>hello</html>").mime is None
    assert probe(b"").mime is None
    p = probe(box(b"ftyp", b"isom\0\0\0\0") + b"\0\0\0")  # truncated: type known, no numbers
    assert p.mime == "video/mp4" and p.duration_seconds is None


UPLOAD = "apps.posts.storage.upload"


@pytest.mark.django_db
def test_upload_uses_real_type_and_measurements(api, tenant):
    # a PNG named and labelled as JPEG is stored as PNG
    f = SimpleUploadedFile("photo.jpg", png(1000, 1000), content_type="image/jpeg")
    with mock.patch(UPLOAD, return_value=("t1/x.png", "https://cdn/t1/x.png")) as up:
        r = api().post("/api/v1/media/", {"file": f, "width": 5, "height": 5}, format="multipart")
    assert r.status_code == 201, r.json()
    assert r.json()["mime_type"] == "image/png" and r.json()["width"] == 1000
    assert up.call_args.args[2] == "image/png"

    # client says 3 s; the file says 61 s
    f = SimpleUploadedFile("v.mp4", mp4(1080, 1920, 61), content_type="application/octet-stream")
    with mock.patch(UPLOAD, return_value=("t1/v.mp4", "https://cdn/t1/v.mp4")):
        r = api().post("/api/v1/media/", {"file": f, "duration_seconds": 3}, format="multipart")
    assert r.status_code == 201, r.json()
    a = MediaAsset.objects.get(id=r.json()["id"])
    assert (a.kind, a.mime_type, a.width, a.height, a.duration_seconds) == ("video", "video/mp4", 1080, 1920, 61)


@pytest.mark.django_db
def test_upload_keeps_client_numbers_only_when_unmeasurable(api, tenant):
    data = box(b"ftyp", b"isom\0\0\0\0isom") + box(b"mdat", b"\0" * 32)  # no moov yet
    f = SimpleUploadedFile("v.mp4", data, content_type="video/mp4")
    with mock.patch(UPLOAD, return_value=("t1/v.mp4", "https://cdn/t1/v.mp4")):
        r = api().post("/api/v1/media/", {"file": f, "duration_seconds": 7.5, "width": 720, "height": 1280},
                       format="multipart")
    assert r.status_code == 201, r.json()
    assert (r.json()["duration_seconds"], r.json()["width"]) == (7.5, 720)


@pytest.mark.django_db
@pytest.mark.parametrize("name,data,ctype", [
    ("evil.jpg", b"<script>alert(1)</script>", "image/jpeg"),
    ("a.gif", b"GIF89a", "image/gif"),
    ("broken.jpg", b"\xff\xd8\xff\xe0\0\x10JFIF", "image/jpeg"),  # JPEG header, no size
])
def test_upload_rejects(api, tenant, name, data, ctype):
    f = SimpleUploadedFile(name, data, content_type=ctype)
    with mock.patch(UPLOAD) as up:
        r = api().post("/api/v1/media/", {"file": f}, format="multipart")
    assert r.status_code == 400
    up.assert_not_called()
