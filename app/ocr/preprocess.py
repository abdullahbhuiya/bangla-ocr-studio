"""Prepare page images for recognition.

Everything here changes only the copy that Tesseract reads. The page in the
finished PDF keeps its original pixels.
"""

from __future__ import annotations

from dataclasses import dataclass

from PIL import Image, ImageChops, ImageFilter, ImageOps

TARGET_DPI = 300
MAX_PIXELS = 80_000_000
MIN_TILT = 0.3
MAX_TILT = 8.0


@dataclass(frozen=True, slots=True)
class Lighting:
    paper_dark: int  # brightness of the paper where it is darkest
    paper_light: int  # and where it is lightest
    ink: int

    @property
    def uneven(self) -> bool:
        return self.paper_light - self.paper_dark > 40

    @property
    def weak(self) -> bool:
        return self.paper_dark - self.ink < 90 or self.paper_light < 190


def _percentile(histogram: list[int], share: float, *, from_top: bool = False) -> int:
    target, seen = sum(histogram) * share, 0
    values = range(255, -1, -1) if from_top else range(256)
    for value in values:
        seen += histogram[value]
        if seen >= target:
            return value
    return 0


def measure_lighting(image: Image.Image) -> Lighting:
    small = image.convert("L").resize((320, 448), Image.Resampling.BOX)
    paper = []
    for top in range(0, 448, 56):
        for left in range(0, 320, 40):
            tile = small.crop((left, top, left + 40, top + 56))
            paper.append(_percentile(tile.histogram(), 0.2, from_top=True))
    paper.sort()
    edge = len(paper) // 20
    detail = image.convert("L")
    if max(detail.size) > 1600:
        scale = 1600 / max(detail.size)
        detail = detail.resize((int(detail.width * scale), int(detail.height * scale)), Image.Resampling.BICUBIC)
    return Lighting(paper[edge], paper[-edge - 1], _percentile(detail.histogram(), 0.01))


def even_lighting(image: Image.Image) -> Image.Image:
    """Remove shadows and grey paper, leaving dark text on white."""
    grey = image.convert("L")
    width, height = grey.size
    factor = max(1, round(min(width, height) / 160))
    small = grey.resize((max(8, width // factor), max(8, height // factor)), Image.Resampling.BOX)
    paper = (
        small.filter(ImageFilter.MaxFilter(9))
        .filter(ImageFilter.GaussianBlur(6))
        .resize((width, height), Image.Resampling.BILINEAR)
    )
    ink = ImageChops.subtract(paper, grey)
    return ImageOps.autocontrast(ImageOps.invert(ink), cutoff=(0.5, 40))


def remove_specks(image: Image.Image) -> Image.Image:
    """Soften scanner grain and isolated dots on poor scans."""
    return image.convert("L").filter(ImageFilter.MedianFilter(3))


def _row_contrast(image: Image.Image, angle: float) -> int:
    turned = image.rotate(angle, resample=Image.Resampling.BILINEAR) if angle else image
    width, height = turned.size
    middle = turned.crop((int(width * 0.08), int(height * 0.05), int(width * 0.92), int(height * 0.95)))
    rows = middle.resize((1, middle.height), Image.Resampling.BOX).tobytes()
    return sum((a - b) ** 2 for a, b in zip(rows, rows[1:]))


def estimate_tilt(image: Image.Image) -> float:
    """Degrees to turn the image counter-clockwise so its lines are level.

    Level text gives sharp steps between rows of ink and rows of paper, so the
    best angle is the one with the strongest steps.
    """
    grey = image.convert("L")
    scale = 700 / max(grey.size)
    if scale < 1:
        grey = grey.resize((max(1, int(grey.width * scale)), max(1, int(grey.height * scale))), Image.Resampling.BOX)
    ink = ImageOps.invert(even_lighting(grey)).point(lambda value: 255 if value > 90 else 0)
    level = _row_contrast(ink, 0)
    limit = int(MAX_TILT)
    best_score, best = max((_row_contrast(ink, angle), angle) for angle in map(float, range(-limit, limit + 1)))
    for step in (0.25, 0.05):
        options = [best + step * n for n in range(-3, 4)]
        best_score, best = max((_row_contrast(ink, angle), angle) for angle in options)
    if abs(best) < MIN_TILT or best_score < level * 1.15:
        return 0.0
    return round(best, 2)


def level(image: Image.Image, angle: float) -> Image.Image:
    white = 255 if image.mode in ("L", "1") else (255,) * len(image.getbands())
    return image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=white)


def enlarge(image: Image.Image, dpi: float) -> tuple[Image.Image, float]:
    """Bring small scans up to the size Tesseract reads best."""
    if dpi <= 0 or dpi >= 220:
        return image, dpi
    factor = min(4.0, TARGET_DPI / dpi)
    pixels = image.width * image.height
    if pixels * factor * factor > MAX_PIXELS:
        factor = (MAX_PIXELS / pixels) ** 0.5
    if factor < 1.15:
        return image, dpi
    size = (round(image.width * factor), round(image.height * factor))
    if image.mode in ("1", "P"):
        image = image.convert("L")
    return image.resize(size, Image.Resampling.LANCZOS), dpi * size[0] / image.width
