"""Turn image files into PDF pages without changing their pixels."""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from pathlib import Path

import img2pdf
from PIL import Image, ImageSequence, UnidentifiedImageError

from app.core.errors import DamagedFile

log = logging.getLogger("app.pdf")

Image.MAX_IMAGE_PIXELS = 400_000_000
A4_INCHES = (8.27, 11.69)


@dataclass(frozen=True, slots=True)
class ConvertedImage:
    pages: int
    width: int
    height: int


def page_dpi(width: int, height: int, dpi: float) -> float:
    """Resolution to place an image at.

    Phones and screenshots store a made-up resolution, which would give a page
    metres wide. Such images are fitted to A4 instead.
    """
    if dpi >= 100:
        inches = sorted((width / dpi, height / dpi))
        if inches[0] >= 1.5 and inches[1] <= 34:
            return dpi
    short, long = A4_INCHES
    if width > height:
        short, long = long, short
    return max(width / short, height / long, 36.0)


def _layout(width: int, height: int, dpi: tuple[float, float]) -> tuple[float, float, float, float]:
    x_dpi, y_dpi = float(dpi[0]), float(dpi[1])
    chosen = page_dpi(width, height, min(x_dpi, y_dpi))
    if chosen == min(x_dpi, y_dpi) and x_dpi != y_dpi:  # fax pages have uneven resolution
        size = width / x_dpi * 72, height / y_dpi * 72
    else:
        size = width / chosen * 72, height / chosen * 72
    return size[0], size[1], size[0], size[1]


def _plain_frame(frame: Image.Image) -> Image.Image:
    """Reduce unusual pixel formats to ones a PDF can hold."""
    if frame.mode in ("RGBA", "LA", "PA") or "transparency" in frame.info:
        rgba = frame.convert("RGBA")
        page = Image.new("RGB", rgba.size, "white")
        page.paste(rgba, mask=rgba.getchannel("A"))
        return page
    if frame.mode.startswith("I;16") or frame.mode in ("I", "F"):
        low, high = frame.convert("F").getextrema()
        span = (high - low) or 1.0
        return frame.convert("F").point(lambda value: value * (255 / span) - low * 255 / span).convert("L")
    if frame.mode not in ("1", "L", "RGB", "P", "CMYK"):
        return frame.convert("RGB")
    return frame


def _reencode(path: Path) -> list[bytes]:
    """Lossless PNG copy of every frame, for files that cannot be embedded as is."""
    copies = []
    with Image.open(path) as image:
        for frame in ImageSequence.Iterator(image):
            plain = _plain_frame(frame.copy())
            orientation = frame.getexif().get(0x0112, 1)
            turn = {3: Image.Transpose.ROTATE_180, 6: Image.Transpose.ROTATE_270, 8: Image.Transpose.ROTATE_90}
            if orientation in turn:
                plain = plain.transpose(turn[orientation])
            buffer = io.BytesIO()
            dpi = frame.info.get("dpi")
            plain.save(buffer, "PNG", **({"dpi": (float(dpi[0]), float(dpi[1]))} if dpi and all(dpi) else {}))
            copies.append(buffer.getvalue())
    return copies


def image_to_pdf(source: Path, target: Path) -> ConvertedImage:
    """Write ``source`` as a PDF with one page per frame."""
    try:
        with Image.open(source) as image:
            frames, (width, height) = getattr(image, "n_frames", 1), image.size
            image.load()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise DamagedFile(str(exc)) from exc

    settings = {"layout_fun": _layout, "rotation": img2pdf.Rotation.ifvalid}
    try:
        data = img2pdf.convert(source.read_bytes(), **settings)
    except Exception as exc:  # img2pdf raises many kinds of error for odd files
        log.info("Re-encoding %s for the PDF: %s", source.name, exc)
        try:
            data = img2pdf.convert(_reencode(source), **settings)
        except Exception as second:
            raise DamagedFile(str(second)) from second
    target.write_bytes(data)
    return ConvertedImage(frames, width, height)
