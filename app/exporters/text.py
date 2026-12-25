"""Plain Unicode text."""

from __future__ import annotations

from pathlib import Path

from app.core.bengali import to_bengali_digits
from app.core.models import DocumentContent


def page_marker(number: int) -> str:
    return f"--- পৃষ্ঠা {to_bengali_digits(number)} / Page {number} ---"


def render_text(document: DocumentContent, *, page_markers: bool = True, join_lines: bool = False) -> str:
    parts = []
    show_markers = page_markers and len(document.pages) > 1
    for page in document.pages:
        body = page.flowing_text if join_lines else page.text
        parts.append(f"{page_marker(page.number)}\n\n{body}".rstrip() if show_markers else body)
    return "\n\n".join(part for part in parts if part) + "\n"


def write_text(
    document: DocumentContent, target: Path, *, page_markers: bool = True, join_lines: bool = False, bom: bool = False
) -> None:
    text = render_text(document, page_markers=page_markers, join_lines=join_lines)
    with target.open("w", encoding="utf-8-sig" if bom else "utf-8", newline="\r\n") as stream:
        stream.write(text)
