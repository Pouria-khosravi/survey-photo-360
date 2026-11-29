"""Storing uploaded 360° photos.

360 cameras write GPS position, serial numbers and the owner's name into EXIF and XMP. A survey
photo shared with a client should carry none of that, so metadata segments are removed from
the JPEG byte stream on upload. This is lossless: the image data is copied as is, nothing is
re-encoded. Only the thumbnail is decoded and re-compressed.
"""
from __future__ import annotations

import io
import struct
from pathlib import Path

from PIL import Image

THUMB_WIDTH = 640

# APP1 (EXIF/XMP) to APP15 and COM. APP0 (JFIF) stays; APP2 can be the ICC profile, which
# affects colours, so it stays as well. APP1 is where cameras put GPS and serial numbers.
_DROP = {0xE1, *range(0xE3, 0xF0), 0xFE}


def strip_jpeg_metadata(data: bytes) -> bytes:
    if data[:2] != b"\xff\xd8":
        raise ValueError("Not a JPEG file.")
    out = io.BytesIO()
    out.write(data[:2])
    i = 2
    while i < len(data):
        if data[i] != 0xFF:
            raise ValueError("Corrupt JPEG marker stream.")
        marker = data[i + 1]
        if marker == 0xDA:  # start of scan: the rest is image data
            out.write(data[i:])
            break
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            out.write(data[i:i + 2])
            i += 2
            continue
        (length,) = struct.unpack(">H", data[i + 2:i + 4])
        if marker not in _DROP:
            out.write(data[i:i + 2 + length])
        i += 2 + length
    return out.getvalue()


def save_photo(data: bytes, dest: Path, thumb: Path) -> tuple[int, int]:
    clean = strip_jpeg_metadata(data)
    with Image.open(io.BytesIO(clean)) as img:
        img.load()
        w, h = img.size
        if abs(w / h - 2.0) > 0.02:
            raise ValueError(f"A 360° photo is twice as wide as it is tall; this one is {w}x{h}.")
        t = img.convert("RGB").resize((THUMB_WIDTH, THUMB_WIDTH // 2), Image.LANCZOS)
    dest.parent.mkdir(parents=True, exist_ok=True)
    thumb.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(clean)
    t.save(thumb, quality=82)
    return w, h
