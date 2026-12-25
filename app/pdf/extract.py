"""Read the text that is already stored in a PDF page.

Bengali PDFs rarely store clean lines. Programs split a line into pieces,
place spaces away from where they belong, and leave gaps between letters that
readers mistake for spaces. The page is rebuilt here from the position of each
character.
"""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf

from app.core.bengali import has_bengali, tidy_extracted
from app.core.models import Line, PageContent, PageSource
from app.core.paragraphs import Row, build_paragraphs

_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP
_BOLD = 16


@dataclass(slots=True)
class _Piece:
    """Characters the PDF drew in one go."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    size: float
    bold: bool
    block: int


def _is_space(char: str) -> bool:
    return char.isspace() or char == "\u00a0"


def _place_spaces(chars: list[tuple[str, bool]], trust_stored: bool) -> str:
    """Keep real spaces and drop the ones guessed inside a Bengali word.

    The reader guesses a space wherever letters stand apart. That works for
    English, but vowel signs around a Bengali letter leave gaps of their own.
    """
    text = []
    for index, (char, guessed) in enumerate(chars):
        if not _is_space(char):
            text.append(char)
            continue
        if guessed and trust_stored:
            before = chars[index - 1][0] if index else ""
            after = chars[index + 1][0] if index + 1 < len(chars) else ""
            if has_bengali(before) and has_bengali(after):
                continue
        text.append(" ")
    return "".join(text)


def _pieces(page: pymupdf.Page) -> list[_Piece]:
    blocks = [b for b in page.get_text("rawdict", flags=_FLAGS)["blocks"] if b["type"] == 0]
    characters = [c for b in blocks for line in b["lines"] for s in line["spans"] for c in s["chars"]]
    solid = sum(not _is_space(c["c"]) for c in characters)
    stored_spaces = sum(_is_space(c["c"]) and not c.get("synthetic") for c in characters)
    trust_spaces = stored_spaces >= solid / 15

    result = []
    for index, block in enumerate(blocks):
        for line in block["lines"]:
            if abs(line["dir"][1]) > 0.1:  # watermark or margin text set at an angle
                continue
            chars = [(c["c"], bool(c.get("synthetic")), span) for span in line["spans"] for c in span["chars"]]
            inked = [(char, span) for char, _, span in chars if not _is_space(char)]
            if not inked:
                continue
            x0, y0, x1, y1 = line["bbox"]
            heavy = sum(bool(s["flags"] & _BOLD) or "bold" in s["font"].lower() for _, s in inked)
            result.append(
                _Piece(
                    text=_place_spaces([(char, made_up) for char, made_up, _ in chars], trust_spaces),
                    x0=x0,
                    y0=y0,
                    x1=x1,
                    y1=y1,
                    size=sum(s["size"] for _, s in inked) / len(inked),
                    bold=heavy > len(inked) / 2,
                    block=index,
                )
            )
    return result


def _same_row(a: _Piece, b: _Piece) -> bool:
    overlap = min(a.y1, b.y1) - max(a.y0, b.y0)
    if overlap < 0.6 * min(a.y1 - a.y0, b.y1 - b.y0):
        return False
    gap = max(a.x0, b.x0) - min(a.x1, b.x1)
    return a.block == b.block or gap < 1.5 * max(a.size, b.size)


def _join_row(pieces: list[_Piece]) -> Row:
    pieces.sort(key=lambda p: p.x0)
    text = pieces[0].text
    for left, right in zip(pieces, pieces[1:]):
        inside_bengali = has_bengali(left.text[-1:]) and has_bengali(right.text[:1])
        needed = 1.2 if inside_bengali else 0.15
        wide = right.x0 - left.x1 > needed * max(left.size, right.size)
        text += (" " if wide else "") + right.text
    weight = sum(len(p.text) for p in pieces)
    line = Line(
        text=tidy_extracted(text),
        left=min(p.x0 for p in pieces),
        top=min(p.y0 for p in pieces),
        right=max(p.x1 for p in pieces),
        bottom=max(p.y1 for p in pieces),
        size=sum(p.size * len(p.text) for p in pieces) / weight,
        bold=sum(p.bold * len(p.text) for p in pieces) > weight / 2,
    )
    return Row(line, pieces[0].block)


def _rows(pieces: list[_Piece]) -> list[Row]:
    rows: list[list[_Piece]] = []
    for piece in pieces:
        if rows and any(_same_row(piece, other) for other in rows[-1]):
            rows[-1].append(piece)
        else:
            rows.append([piece])
    return [row for row in map(_join_row, rows) if row.line.text]


def extract_page(page: pymupdf.Page) -> PageContent:
    blocks = build_paragraphs(_rows(_pieces(page)), measured=False)
    return PageContent(
        number=page.number + 1,
        source=PageSource.EXISTING if blocks else PageSource.BLANK,
        width=page.rect.width,
        height=page.rect.height,
        blocks=blocks,
    )


def merge_scan_and_text(scan: PageContent, stored: PageContent) -> PageContent:
    """Combine recognised text with the digital text printed on the same scan."""
    seen = {"".join(block.text.split()) for block in scan.blocks}
    extra = [block for block in stored.blocks if "".join(block.text.split()) not in seen]
    if not extra:
        return scan
    ordered = list(scan.blocks)
    for block in extra:
        top = block.lines[0].top
        position = next((i for i, other in enumerate(ordered) if other.lines[0].top > top), len(ordered))
        ordered.insert(position, block)
    return PageContent(scan.number, PageSource.MIXED, scan.width, scan.height, ordered)
