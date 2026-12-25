"""Look at every page of a PDF and decide what it needs."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import pymupdf
from PIL import Image

from app.core.bengali import TextProblem, assess_text
from app.core.errors import DamagedFile, ProtectedPdf
from app.ocr.preprocess import estimate_tilt

log = logging.getLogger("app.pdf")
pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)

SCAN_SHARE = 0.55  # an image covering this much of the page makes it a scan
FEW_CHARACTERS = 80  # a stamp, page number or scanner name, not a page of text
STRAIGHTEN_FROM = 0.5  # degrees


class Action(StrEnum):
    KEEP = "keep"  # good text is already there
    READ = "read"  # picture of a page: add a text layer
    READ_AROUND = "read_around"  # scan with a little digital text: read the rest
    REDRAW = "redraw"  # stored text is unusable: replace the page with an image
    BLANK = "blank"


@dataclass(slots=True)
class PagePlan:
    number: int
    action: Action
    problem: TextProblem = TextProblem.NONE
    tilt: float = 0.0
    printed_text: bool = False  # visible digital text to keep beside the recognised text

    @property
    def needs_ocr(self) -> bool:
        return self.action in (Action.READ, Action.READ_AROUND, Action.REDRAW)


@dataclass(slots=True)
class DocumentPlan:
    pages: list[PagePlan] = field(default_factory=list)
    title: str = ""
    tagged: bool = False
    signed: bool = False

    @property
    def to_read(self) -> list[PagePlan]:
        return [page for page in self.pages if page.needs_ocr]


def open_pdf(path: Path) -> pymupdf.Document:
    try:
        document = pymupdf.open(path, filetype="pdf")
    except Exception as exc:
        raise DamagedFile(str(exc)) from exc
    if document.is_encrypted or document.needs_pass or document.metadata.get("encryption"):
        document.close()
        raise ProtectedPdf()
    if document.page_count == 0:
        document.close()
        raise DamagedFile("The PDF has no pages.")
    return document


def count_pages(path: Path) -> int:
    with open_pdf(path) as document:
        return document.page_count


def is_tagged(document: pymupdf.Document) -> bool:
    kind, _ = document.xref_get_key(document.pdf_catalog(), "StructTreeRoot")
    return kind not in ("null", "undefined")


def _area(rect: tuple[float, float, float, float]) -> float:
    return max(0.0, rect[2] - rect[0]) * max(0.0, rect[3] - rect[1])


def _clip(rect: tuple[float, ...], page: pymupdf.Rect) -> tuple[float, float, float, float]:
    return (max(rect[0], page.x0), max(rect[1], page.y0), min(rect[2], page.x1), min(rect[3], page.y1))


def _hidden_characters(page: pymupdf.Page) -> int:
    return sum(
        sum(not chr(char[0]).isspace() for char in span["chars"] if 0 < char[0] < 0x110000)
        for span in page.get_texttrace()
        if span["type"] == 3 or span.get("opacity", 1) == 0
    )


def plan_page(page: pymupdf.Page) -> PagePlan:
    number = page.number + 1
    marks = page.get_bboxlog()
    kinds = {kind for kind, _ in marks}
    page_area = _area(tuple(page.rect)) or 1.0
    images = [_area(_clip(rect, page.rect)) for kind, rect in marks if kind in ("fill-image", "fill-imgmask")]
    image_share = min(1.0, sum(images) / page_area)

    text = page.get_text("text")
    solid = sum(not ch.isspace() for ch in text)
    if solid == 0:
        return PagePlan(number, Action.READ if marks else Action.BLANK)

    hidden = _hidden_characters(page) if "ignore-text" in kinds else 0
    visible = max(0, solid - hidden)
    scan = image_share >= SCAN_SHARE
    fonts = [font[3] for font in page.get_fonts()]
    quality = assess_text(text, fonts, from_scan=scan and visible < FEW_CHARACTERS and hidden > 0)

    if not quality.usable:
        action = Action.READ_AROUND if visible == 0 else Action.REDRAW
        return PagePlan(number, action, quality.problem)
    if scan and visible < FEW_CHARACTERS and hidden < FEW_CHARACTERS:
        return PagePlan(number, Action.READ_AROUND, TextProblem.EMPTY, printed_text=visible > 0 and hidden == 0)
    return PagePlan(number, Action.KEEP)


def render_small(page: pymupdf.Page, dpi: int = 90) -> Image.Image:
    pixels = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    return Image.frombytes("L", (pixels.width, pixels.height), pixels.samples)


def plan_document(
    path: Path,
    *,
    force: bool = False,
    straighten: bool = False,
    on_page: Callable[[int, int], None] = lambda number, total: None,
) -> DocumentPlan:
    with open_pdf(path) as document:
        plan = DocumentPlan(
            title=(document.metadata.get("title") or "").strip(),
            tagged=is_tagged(document),
            signed=document.get_sigflags() >= 3,
        )
        total = document.page_count
        for page in document:
            on_page(page.number + 1, total)
            try:
                entry = PagePlan(page.number + 1, Action.REDRAW) if force else plan_page(page)
                if straighten and entry.needs_ocr:
                    tilt = estimate_tilt(render_small(page))
                    entry.tilt = tilt if abs(tilt) >= STRAIGHTEN_FROM else 0.0
            except Exception:  # a page we cannot read is a page to look at with OCR
                log.warning("Page %d could not be inspected", page.number + 1, exc_info=True)
                entry = PagePlan(page.number + 1, Action.REDRAW)
            plan.pages.append(entry)
        return plan
