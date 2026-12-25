"""Group printed lines into paragraphs, for scans and digital pages alike."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from app.core.models import Block, Line

_SENTENCE_END = tuple("।.?!:॥")
# ১।  (২)  ক)  a.  iv)  •
_MARKER = re.compile("[(\\[]?(?:[০-৯0-9]{1,3}|[অ-হ]|[A-Za-z]|[ivxIVX]{1,4})[)\\].।:৷|]|[•●▪◦■–—-]")
_LISTED = re.compile(f"(?:{_MARKER.pattern})\\s+\\S")


@dataclass(frozen=True, slots=True)
class Row:
    line: Line
    block: int  # lines the reader placed in the same area share a number


def join_markers(rows: list[Row]) -> list[Row]:
    """Put list numbers back in front of their items.

    Tesseract takes a column of numbers for a text block of its own.
    """
    markers = [row for row in rows if _MARKER.fullmatch(row.line.text)]
    joined, result = {}, []
    for marker in markers:
        line, best = marker.line, None
        for row in rows:
            other = row.line
            shared = min(line.bottom, other.bottom) - max(line.top, other.top)
            beside = shared > 0.5 * min(line.bottom - line.top, other.bottom - other.top)
            gap = other.left - line.right
            if row is not marker and beside and 0 <= gap < 8 * max(line.size, other.size):
                if best is None or other.left < best.line.left:
                    best = row
        if best is not None and id(best) not in joined and not _MARKER.fullmatch(best.line.text):
            joined[id(best)] = marker
    used = {id(marker) for marker in joined.values()}
    for row in rows:
        if id(row) in used:
            continue
        marker = joined.get(id(row))
        if marker is not None:
            text = f"{marker.line.text} {row.line.text}"
            row = Row(replace(row.line, text=text, left=marker.line.left), row.block)
        result.append(row)
    return result


def _typical_pitch(rows: list[Row]) -> float:
    """Usual distance between two lines of one paragraph."""
    steps = []
    for above, below in zip(rows, rows[1:]):
        step = below.line.bottom - above.line.bottom
        size = max(above.line.size, below.line.size)
        if 0.5 * size < step < 4 * size and 0.75 < below.line.size / (above.line.size or 1) < 1.33:
            steps.append(step)
    steps.sort()
    return steps[int(len(steps) * 0.35)] if steps else 0.0


def _margins(line: Line, rows: list[Row]) -> tuple[float, float]:
    """Edges of the column a line belongs to."""
    left, right = line.left, line.right
    for row in rows:
        other = row.line
        shared = min(line.right, other.right) - max(line.left, other.left)
        if shared > 0.5 * min(line.width, other.width):
            left, right = min(left, other.left), max(right, other.right)
    return left, right


def _next_word_would_fit(previous: Line, line: Line, right: float) -> bool:
    """If it would have fitted, the writer ended the line on purpose."""
    first = line.text.split(maxsplit=1)[0]
    word = line.width * len(first) / max(1, len(line.text))
    return right - previous.right > 1.15 * word + 0.4 * previous.size


def _starts_paragraph(rows: list[Row], index: int, pitch: float, tolerance: float) -> bool:
    before, now = rows[index - 1], rows[index]
    previous, line = before.line, now.line
    size = max(previous.size, line.size) or 1.0
    if _LISTED.match(line.text) and (_LISTED.match(previous.text) or line.left < previous.left - 0.8 * size):
        return True
    ratio = line.size / (previous.size or size)
    if not 1 / tolerance <= ratio <= tolerance or previous.bold != line.bold:
        return True
    left, right = _margins(previous, rows)
    on_purpose = _next_word_would_fit(previous, line, right)
    ended = previous.text.endswith(_SENTENCE_END)
    if line.bottom < previous.bottom - 0.5 * size:  # the text moved to the next column
        return on_purpose or ended
    step = line.bottom - previous.bottom
    if pitch and step > 1.3 * pitch and step - pitch > 0.3 * size:
        return True
    own_left, _ = _margins(line, rows)
    indented = line.left > own_left + 1.2 * size and previous.left < line.left - 0.8 * size
    if indented and _LISTED.match(previous.text):  # the item goes on beside its number
        indented = False
    return indented or on_purpose or (before.block != now.block and ended and step > 1.15 * (pitch or step))


def build_paragraphs(rows: list[Row], *, measured: bool) -> list[Block]:
    """``measured`` sizes come from an image and vary a little by line."""
    if not rows:
        return []
    pitch = _typical_pitch(rows)
    tolerance = 1.35 if measured else 1.12
    blocks = [Block([rows[0].line])]
    for index in range(1, len(rows)):
        if _starts_paragraph(rows, index, pitch, tolerance):
            blocks.append(Block([rows[index].line]))
        else:
            blocks[-1].lines.append(rows[index].line)
    return blocks
