"""Markdown with headings, paragraphs and page separators."""

from __future__ import annotations

import re
from pathlib import Path

from app.core.models import BlockKind, DocumentContent

_INLINE = re.compile(r"([\\`*_\[\]<>|~])")
_LINE_START = re.compile(r"^(#{1,6}\s|[+-]\s|=+$|-+$|>|\d+[.)]\s)")


def escape(text: str) -> str:
    """Stop ordinary characters from being read as formatting."""
    text = _INLINE.sub(r"\\\1", text)
    match = _LINE_START.match(text)
    if match and not match.group()[0].isdigit():  # "1. " stays a numbered list
        text = "\\" + text
    return text


def render_markdown(document: DocumentContent) -> str:
    pages = []
    for page in document.pages:
        parts = [] if len(document.pages) == 1 else [f"<!-- Page {page.number} -->"]
        for block in page.blocks:
            text = escape(block.text)
            parts.append(f"{'#' * block.level} {text}" if block.kind is BlockKind.HEADING else text)
        pages.append("\n\n".join(parts))
    return "\n\n---\n\n".join(pages) + "\n"


def write_markdown(document: DocumentContent, target: Path) -> None:
    target.write_text(render_markdown(document), encoding="utf-8", newline="\n")
