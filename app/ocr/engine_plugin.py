"""OCRmyPDF plugin: better Bengali input, clean text layer, page results.

OCRmyPDF loads this module by name. The running job is handed over through
``SESSION`` because plugins receive no custom arguments. OCRmyPDF is run with
threads, so the plugin and the job share one process.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ocrmypdf import hookimpl
from ocrmypdf.builtin_plugins import tesseract_ocr
from ocrmypdf.pluginspec import OrientationConfidence
from PIL import Image

from app.ocr import hocr, preprocess, second_reading, text_layer
from app.paths import Layout

log = logging.getLogger("app.ocr")

SURE_ORIENTATION = 3.0


@dataclass
class Session:
    """What one OCRmyPDF run shares with the application."""

    page_numbers: list[int]  # original page number of each page in this run
    enhance: str = "auto"  # auto, strong or off
    layout: Layout | None = None  # given if Bengali pages are to be read twice
    on_page: Callable[[int, str], None] = lambda page, state: None
    check_cancelled: Callable[[], None] = lambda: None
    pages: dict[int, hocr.HocrPage] = field(default_factory=dict)
    failed: dict[int, str] = field(default_factory=dict)
    tilt: dict[int, float] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def original(self, index: int) -> int:
        return self.page_numbers[index] if index < len(self.page_numbers) else index + 1


SESSION: Session | None = None


def _page_index(path: Path) -> int:
    match = re.match(r"(\d+)", path.name)
    return int(match.group(1)) - 1 if match else 0


def _improve(image: Image.Image, session: Session, index: int) -> Image.Image:
    dpi = image.info.get("dpi", (300, 300))
    result, new_dpi = preprocess.enlarge(image, float(dpi[0]))
    if session.enhance != "off" and image.mode != "1":
        lighting = preprocess.measure_lighting(result)
        if session.enhance == "strong":
            result = preprocess.even_lighting(preprocess.remove_specks(result))
        elif lighting.uneven or lighting.weak:
            result = preprocess.even_lighting(result)
    angle = preprocess.estimate_tilt(result)
    if angle:
        session.tilt[index] = angle
        if result.mode in ("1", "P"):
            result = result.convert("L")
        result = preprocess.level(result, angle)
    if result is not image:
        result.info["dpi"] = (new_dpi, new_dpi * float(dpi[1]) / float(dpi[0]))
    return result


@hookimpl
def filter_ocr_image(page: Any, image: Image.Image) -> Image.Image:
    session = SESSION
    if session is not None:
        session.check_cancelled()
        try:
            image = _improve(image, session, page.pageno)
        except Exception:  # recognition still works on the untouched image
            log.warning("Page %d could not be enhanced", session.original(page.pageno), exc_info=True)
            session.tilt.pop(page.pageno, None)
    return tesseract_ocr.filter_ocr_image(page, image)


def _spelling(reading: hocr.Reading, image: Path, options: Any, session: Session) -> list[list[str]]:
    """The final words of a page."""
    if session.layout is None or "ben" not in options.languages or not second_reading.is_wanted(reading):
        return hocr.plain_words(reading)
    session.check_cancelled()
    timeout = options.tesseract.timeout or 180.0
    return second_reading.combine(reading, second_reading.read_again(image, session.layout, timeout))


class BengaliTesseractEngine(tesseract_ocr.TesseractOcrEngine):
    """Tesseract, plus orientation for sideways Bengali and clean text."""

    @staticmethod
    def get_orientation(input_file: Path, options: Any) -> OrientationConfidence:
        ask = tesseract_ocr.TesseractOcrEngine.get_orientation
        options = options.model_copy(deep=True)
        options.tesseract.oem = None  # the direction model is of the older kind, not LSTM
        upright = ask(input_file, options)
        if upright.confidence >= SURE_ORIENTATION:
            return upright
        # The line above Bengali letters joins whole words. On a sideways page
        # Tesseract's detector mistakes those for rules and gives up, so show
        # it the page turned a quarter and correct the answer.
        turned_file = input_file.with_name(f"{input_file.stem}_turned.png")
        with Image.open(input_file) as image:
            dpi = image.info.get("dpi", (300, 300))
            image.convert("L").rotate(-90, expand=True).save(turned_file, dpi=dpi)
        turned = ask(turned_file, options)
        if turned.confidence > upright.confidence:
            return OrientationConfidence((turned.angle - 90) % 360, turned.confidence)
        return upright

    @staticmethod
    def get_deskew(input_file: Path, options: Any) -> float:
        with Image.open(input_file) as image:
            return preprocess.estimate_tilt(image)

    @staticmethod
    def generate_pdf(input_file: Path, output_pdf: Path, output_text: Path, options: Any) -> None:
        session = SESSION
        if session is None:
            tesseract_ocr.TesseractOcrEngine.generate_pdf(input_file, output_pdf, output_text, options)
            return
        index = _page_index(Path(input_file))
        number = session.original(index)
        session.check_cancelled()
        session.on_page(number, "started")
        tesseract_ocr.TesseractOcrEngine.generate_pdf(input_file, output_pdf, output_text, options)
        session.check_cancelled()

        output_pdf = Path(output_pdf)
        hocr_file = output_pdf.with_suffix(".hocr")
        if not hocr_file.exists() or output_pdf.stat().st_size == 0:
            session.failed[number] = "timeout"
            session.on_page(number, "failed")
            return
        page = hocr.parse(
            hocr_file.read_bytes(), number, lambda reading: _spelling(reading, Path(input_file), options, session)
        )
        session.check_cancelled()
        text_layer.rewrite(output_pdf, page.raw_words, page.words, session.tilt.get(index, 0.0))
        Path(output_text).write_text(page.content.text, encoding="utf-8")
        with session.lock:
            session.pages[number] = page
        session.on_page(number, "finished")


@hookimpl
def get_ocr_engine(options: Any) -> BengaliTesseractEngine:
    return BengaliTesseractEngine()


class SilentProgress:
    """OCRmyPDF asks for a progress bar; pages are reported by the engine."""

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs

    def __enter__(self) -> SilentProgress:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def update(self, n: float = 1, *, completed: float | None = None) -> None:
        if SESSION is not None:
            SESSION.check_cancelled()


@hookimpl
def get_progressbar_class() -> type[SilentProgress]:
    return SilentProgress
