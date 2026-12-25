"""Adjust the invisible text PDF that Tesseract writes for each page.

Tesseract stores every word as UTF-16 codes in logical order, which is what
keeps Bengali words whole when a reader searches or copies. This module only
swaps the words for their cleaned spelling and, if the page was levelled for
recognition, tilts the text back so it lies over the original image.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import pikepdf

from app.core import bengali

_WORD = re.compile(rb"([\d.]+) Tz \[ <([0-9A-Fa-f]*)> \] TJ")


def _decode(codes: bytes) -> str:
    return bytes.fromhex(codes.decode("ascii")).decode("utf-16-be", "replace")


def _encode(text: str) -> bytes:
    return text.encode("utf-16-be").hex().upper().encode("ascii")


def _units(text: str) -> int:
    return len(text.encode("utf-16-be")) // 2


def replace_words(content: bytes, raw: list[str], clean: list[str]) -> bytes:
    """Swap each stored word for its cleaned form, keeping its printed width."""
    matches = list(_WORD.finditer(content))
    aligned = len(matches) == len(raw) == len(clean) and all(
        _decode(m.group(2)).strip() == word for m, word in zip(matches, raw)
    )
    position = -1

    def swap(match: re.Match[bytes]) -> bytes:
        nonlocal position
        position += 1
        old = _decode(match.group(2))
        word = clean[position] if aligned else bengali.clean_ocr_word(old.strip())
        if not word:
            return b""
        new = word + (" " if old.endswith(" ") else "")
        if new == old:
            return match.group()
        stretch = float(match.group(1)) * _units(old) / _units(new)
        return b"%.3f Tz [ <%s> ] TJ" % (stretch, _encode(new))

    return _WORD.sub(swap, content)


def tilt_back(content: bytes, angle: float, width: float, height: float) -> bytes:
    """Turn the text clockwise by ``angle`` degrees about the page centre."""
    turn = math.radians(-angle)
    cos, sin = math.cos(turn), math.sin(turn)
    x, y = width / 2, height / 2
    matrix = (cos, sin, -sin, cos, x - cos * x + sin * y, y - sin * x - cos * y)
    return b"q %s cm\n%s\nQ\n" % (" ".join(f"{value:.6f}" for value in matrix).encode("ascii"), content)


def rewrite(path: Path, raw: list[str], clean: list[str], angle: float = 0.0) -> None:
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        content = replace_words(page.Contents.read_bytes(), raw, clean)
        if angle:
            box = [float(value) for value in page.mediabox]
            content = tilt_back(content, angle, box[2] - box[0], box[3] - box[1])
        page.Contents = pdf.make_stream(content)
        pdf.save(path)
