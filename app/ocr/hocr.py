"""Read Tesseract's hOCR output into the document model."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field

from app.core import bengali
from app.core.models import Line, PageContent, PageSource
from app.core.paragraphs import Row, build_paragraphs, join_markers

_ILLEGAL_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_LINE_CLASSES = {"ocr_line", "ocr_header", "ocr_caption", "ocr_textfloat"}
Box = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    box: Box  # pixels
    confidence: float


@dataclass(slots=True)
class PrintedLine:
    box: Box
    size: float
    area: int
    words: list[Word]


@dataclass(slots=True)
class Reading:
    """What Tesseract reported for one page image."""

    width: float = 0.0
    height: float = 0.0
    dpi: float = 0.0
    lines: list[PrintedLine] = field(default_factory=list)


@dataclass(slots=True)
class HocrPage:
    content: PageContent
    raw_words: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)  # corrected, same order and count


def _properties(title: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for part in title.split(";"):
        if part.strip():
            name, *values = part.split()
            found[name] = values
    return found


def _numbers(values: list[str] | None, count: int) -> tuple[float, ...]:
    try:
        numbers = tuple(float(v) for v in (values or [])[:count])
    except ValueError:
        numbers = ()
    return numbers if len(numbers) == count else (0.0,) * count


def _classes(element: ET.Element) -> set[str]:
    return set((element.get("class") or "").split())


def _title(element: ET.Element) -> dict[str, list[str]]:
    return _properties(element.get("title") or "")


def read(data: bytes | str) -> Reading:
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else data
    root = ET.fromstring(_ILLEGAL_XML.sub("", text).encode("utf-8"))
    reading = Reading()
    for element in root.iter():
        if "ocr_page" in _classes(element):
            properties = _title(element)
            _, _, reading.width, reading.height = _numbers(properties.get("bbox"), 4)
            reading.dpi = _numbers(properties.get("scan_res"), 2)[0]
            break
    for index, area in enumerate(e for e in root.iter() if "ocr_carea" in _classes(e)):
        for element in area.iter():
            if not _classes(element) & _LINE_CLASSES:
                continue
            properties = _title(element)
            words = []
            for item in element.iter():
                if "ocrx_word" in _classes(item):
                    about = _title(item)
                    box = _numbers(about.get("bbox"), 4)
                    confidence = _numbers(about.get("x_wconf"), 1)[0]
                    words.append(Word("".join(item.itertext()).strip(), box, confidence))  # type: ignore[arg-type]
            size = _numbers(properties.get("x_size"), 1)[0]
            reading.lines.append(PrintedLine(_numbers(properties.get("bbox"), 4), size, index, words))  # type: ignore[arg-type]
    return reading


def plain_words(reading: Reading) -> list[list[str]]:
    return [[bengali.clean_ocr_word(word.text) for word in line.words] for line in reading.lines]


def _is_noise(words: list[str], confidence: float) -> bool:
    text = "".join(words)
    return len(text) <= 3 and confidence < 30 or not any(ch.isalnum() for ch in text) and confidence < 45


def parse(
    data: bytes | str, number: int, correct: Callable[[Reading], list[list[str]]] = plain_words
) -> HocrPage:
    """Build a page. ``correct`` returns the final spelling of every word, line by line."""
    reading = read(data)
    page = PageContent(number=number, source=PageSource.OCR)
    result = HocrPage(page)
    scale = 72 / reading.dpi if reading.dpi > 0 else 1.0  # everything downstream is in points
    page.width, page.height = reading.width * scale, reading.height * scale
    rows = []
    for printed, words in zip(reading.lines, correct(reading), strict=True):
        line = _finish_line(printed, words, result, scale)
        if line:
            rows.append(Row(line, printed.area))
    page.blocks = build_paragraphs(join_markers(rows), measured=True)
    if not page.blocks:
        page.source = PageSource.BLANK
    return result


def _finish_line(printed: PrintedLine, words: list[str], result: HocrPage, scale: float) -> Line | None:
    clean = bengali.attach_dandas(words)
    weight = sum(len(w) for w in clean)
    confidence = sum(o.confidence * len(w) for o, w in zip(printed.words, clean)) / weight if weight else 0.0
    if clean and _is_noise(clean, confidence):
        clean = [""] * len(clean)
    result.raw_words += [word.text for word in printed.words]
    result.words += clean
    text = " ".join(w for w in clean if w)
    if not text:
        return None
    left, top, right, bottom = (value * scale for value in printed.box)
    return Line(text, left, top, right, bottom, size=printed.size * scale or bottom - top, confidence=confidence)
