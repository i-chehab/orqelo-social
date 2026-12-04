"""Read an upload's real type, size and duration from its bytes.

The browser's Content-Type and the width/height/duration the client sends are
only hints: a renamed PNG would otherwise be stored as image/jpeg and pass the
Instagram JPEG check, then fail at publish time. Pure Python, no ffprobe or
Pillow needed: JPEG/PNG headers and the MP4/QuickTime box tree are enough.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import BinaryIO


@dataclass
class Probe:
    mime: str | None            # None = not a type we accept
    width: int | None = None
    height: int | None = None
    duration_seconds: float | None = None


# Top-level QuickTime atoms an old .mov may start with (no ftyp).
_MOV_FIRST = {b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot"}
_QT_BRANDS = {b"qt  "}


def sniff(f: BinaryIO) -> Probe:
    f.seek(0)
    head = f.read(32)
    f.seek(0)
    try:
        if head[:3] == b"\xff\xd8\xff":
            return Probe("image/jpeg", *(_jpeg_size(f) or (None, None)))
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return Probe("image/png", *(_png_size(head) or (None, None)))
        if len(head) >= 12 and head[4:8] == b"ftyp":
            mime = "video/quicktime" if head[8:12] in _QT_BRANDS else "video/mp4"
            return _mp4(f, mime)
        if len(head) >= 8 and head[4:8] in _MOV_FIRST:
            return _mp4(f, "video/quicktime")
    finally:
        f.seek(0)
    return Probe(None)


# ---------------------------------------------------------------- images
def _png_size(head: bytes):
    if head[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", head[16:24])
    return (w, h) if w and h else None


_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def _exif_orientation(data: bytes) -> int:
    """Orientation tag (0x0112) from an APP1 Exif payload; 1 when absent."""
    if data[:6] != b"Exif\0\0":
        return 1
    t = data[6:]
    end = {b"II": "<", b"MM": ">"}.get(t[:2])
    if not end or len(t) < 8:
        return 1
    ifd = struct.unpack(end + "I", t[4:8])[0]
    if ifd + 2 > len(t):
        return 1
    count = struct.unpack(end + "H", t[ifd:ifd + 2])[0]
    for i in range(count):
        e = ifd + 2 + 12 * i
        if e + 12 > len(t):
            break
        tag, _typ, _n = struct.unpack(end + "HHI", t[e:e + 8])
        if tag == 0x0112:
            return struct.unpack(end + "H", t[e + 8:e + 10])[0]
    return 1


def _jpeg_size(f: BinaryIO, limit: int = 4 * 1024 * 1024):
    """Walk the marker segments to the first SOFn (baseline or progressive).
    Size is as displayed: an Exif orientation of 5-8 (90° turns) swaps it."""
    orientation = 1
    f.seek(2)
    while f.tell() < limit:
        b = f.read(1)
        if not b:
            return None
        if b != b"\xff":
            continue
        marker = f.read(1)
        while marker == b"\xff":  # fill bytes
            marker = f.read(1)
        if not marker:
            return None
        m = marker[0]
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:  # no length
            continue
        if m == 0xD9:  # end of image
            return None
        raw = f.read(2)
        if len(raw) < 2:
            return None
        seg_len = struct.unpack(">H", raw)[0]
        if m in _SOF:
            data = f.read(5)
            if len(data) < 5:
                return None
            h, w = struct.unpack(">HH", data[1:5])
            if not (w and h):
                return None
            return (h, w) if orientation in (5, 6, 7, 8) else (w, h)
        if m == 0xE1 and orientation == 1 and seg_len > 8:
            orientation = _exif_orientation(f.read(min(seg_len - 2, 64 * 1024)))
            f.seek(-min(seg_len - 2, 64 * 1024), 1)
        f.seek(seg_len - 2, 1)
    return None


# ---------------------------------------------------------------- video
_CONTAINERS = {b"moov", b"trak", b"mdia", b"edts"}


def _boxes(f: BinaryIO, start: int, end: int):
    """Yield (type, payload_start, box_end) for boxes in [start, end)."""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        hdr = f.read(8)
        if len(hdr) < 8:
            return
        size, typ = struct.unpack(">I4s", hdr)
        payload = pos + 8
        if size == 1:  # 64-bit size
            big = f.read(8)
            if len(big) < 8:
                return
            size = struct.unpack(">Q", big)[0]
            payload = pos + 16
        elif size == 0:  # to end of file
            size = end - pos
        if size < 8 or pos + size > end:
            return
        yield typ, payload, pos + size
        pos += size


def _file_end(f: BinaryIO) -> int:
    f.seek(0, 2)
    return f.tell()


def _mp4(f: BinaryIO, mime: str) -> Probe:
    p = Probe(mime)
    end = _file_end(f)
    moov = next(((s, e) for t, s, e in _boxes(f, 0, end) if t == b"moov"), None)
    if not moov:
        return p
    for typ, s, e in _boxes(f, *moov):
        if typ == b"mvhd":
            f.seek(s)
            ver = f.read(1)
            f.read(3)
            if ver == b"\x01":
                f.read(16)
                timescale, duration = struct.unpack(">IQ", f.read(12))
            else:
                f.read(8)
                timescale, duration = struct.unpack(">II", f.read(8))
            if timescale and duration and duration != 0xFFFFFFFF:
                p.duration_seconds = round(duration / timescale, 3)
        elif typ == b"trak" and p.width is None:
            size = _video_track_size(f, s, e)
            if size:
                p.width, p.height = size
    return p


def _video_track_size(f: BinaryIO, start: int, end: int):
    """Display size of a video track (tkhd), turned 90° when the matrix says so."""
    tkhd = None
    is_video = False
    for typ, s, e in _boxes(f, start, end):
        if typ == b"tkhd":
            tkhd = s
        elif typ == b"mdia":
            for t2, s2, _e2 in _boxes(f, s, e):
                if t2 == b"hdlr":
                    f.seek(s2 + 8)  # version/flags + pre_defined
                    is_video = f.read(4) == b"vide"
    if not (tkhd is not None and is_video):
        return None
    f.seek(tkhd)
    ver = f.read(1)
    f.read(3)
    f.read(32 if ver == b"\x01" else 20)  # times, track id, reserved, duration
    f.read(16)  # reserved, layer, alt group, volume, reserved
    matrix = struct.unpack(">9i", f.read(36))
    w, h = (v >> 16 for v in struct.unpack(">II", f.read(8)))
    if not (w and h):
        return None
    a, b = matrix[0], matrix[1]
    if a == 0 and b != 0:  # rotated ±90°: phones store portrait video this way
        w, h = h, w
    return w, h
