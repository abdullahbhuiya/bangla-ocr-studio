"""The document model every exporter reads.

Text recognised by OCR and text that was already in a PDF both end up here, so
TXT, Markdown and Word files contain every page in its original order.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.core import lexicon


class PageSource(StrEnum):
    OCR = "ocr"  # recognised from an image of the page
    EXISTING = "existing"  # the PDF already had usable text
    MIXED = "mixed"  # scan with some digital text on top
    BLANK = "blank"


class BlockKind(StrEnum):
    PARAGRAPH = "paragraph"
    HEADING = "heading"


@dataclass(slots=True)
class Line:
    text: str
    left: float = 0.0
    top: float = 0.0
    right: float = 0.0
    bottom: float = 0.0
    size: float = 0.0  # text height, in the page's own units
    bold: bool = False
    confidence: float | None = None

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def width(self) -> float:
        return self.right - self.left


@dataclass(slots=True)
class Block:
    lines: list[Line]
    kind: BlockKind = BlockKind.PARAGRAPH
    level: int = 0  # 1-3 for headings

    @property
    def text(self) -> str:
        return join_lines(line.text for line in self.lines)

    @property
    def size(self) -> float:
        weight = sum(max(1, len(line.text)) for line in self.lines)
        return sum(line.size * max(1, len(line.text)) for line in self.lines) / max(1, weight)


@dataclass(slots=True)
class PageContent:
    number: int  # starts at 1
    source: PageSource
    width: float = 0.0
    height: float = 0.0
    blocks: list[Block] = field(default_factory=list)

    @property
    def text(self) -> str:
        """The page as it reads, one output line per printed line."""
        return "\n\n".join("\n".join(line.text for line in block.lines) for block in self.blocks)

    @property
    def flowing_text(self) -> str:
        """The page with each paragraph joined into one line."""
        return "\n\n".join(block.text for block in self.blocks)

    @property
    def confidence(self) -> float | None:
        scored = [
            (line.confidence, len(line.text))
            for block in self.blocks
            for line in block.lines
            if line.confidence is not None
        ]
        total = sum(weight for _, weight in scored)
        return sum(value * weight for value, weight in scored) / total if total else None


@dataclass(slots=True)
class DocumentContent:
    title: str
    pages: list[PageContent] = field(default_factory=list)

    @property
    def character_count(self) -> int:
        return sum(len(line.text) for page in self.pages for block in page.blocks for line in block.lines)


_ENGLISH_BREAK = re.compile("[A-Za-z]-$")
_BENGALI_BREAK = re.compile("([\u0980-\u09ff]+)-$")
_BENGALI_START = re.compile("[\u0985-\u09b9\u09dc-\u09df][\u0980-\u09ff]*")


def join_lines(lines: Any) -> str:
    """Join printed lines into one paragraph, undoing end-of-line hyphens."""
    result = ""
    for raw in lines:
        text = raw.strip()
        if not text:
            continue
        if not result:
            result = text
        elif _ENGLISH_BREAK.search(result) and text[0].isascii() and text[0].islower():
            result = result[:-1] + text
        elif (half := _BENGALI_BREAK.search(result)) and (rest := _BENGALI_START.match(text)):
            # A real word was divided; otherwise the hyphen belongs there: ঢাকা-চট্টগ্রাম.
            divided = half.group(1) + rest.group() in lexicon.bengali_words()
            result = (result[:-1] if divided else result) + text
        else:
            result = f"{result} {text}"
    return result
