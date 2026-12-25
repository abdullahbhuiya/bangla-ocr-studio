"""Tell headings from body text by comparing letter sizes."""

from __future__ import annotations

from app.core.models import Block, BlockKind, DocumentContent, PageSource

_SENTENCE_END = tuple("।,;॥")
# Measured letter heights vary from line to line in a scan, so a scanned
# heading has to stand out more than one whose font size is known.
_NEEDED = {PageSource.OCR: 1.28, PageSource.MIXED: 1.28, PageSource.EXISTING: 1.15}


def _body_size(blocks: list[Block]) -> float:
    sizes = sorted((line.size, len(line.text)) for block in blocks for line in block.lines if line.size > 0)
    half, seen = sum(count for _, count in sizes) / 2, 0
    for size, count in sizes:
        seen += count
        if seen >= half:
            return size
    return 0.0


def _could_be_heading(block: Block) -> bool:
    text = block.text
    return (
        len(block.lines) <= 3
        and 2 <= len(text) <= 160
        and len(text.split()) <= 20
        and any(ch.isalpha() for ch in text)
        and not text.endswith(_SENTENCE_END)
    )


def mark_headings(document: DocumentContent) -> DocumentContent:
    """Set ``kind`` and ``level`` on every block, in place."""
    for sources in ((PageSource.OCR, PageSource.MIXED), (PageSource.EXISTING,)):
        pages = [page for page in document.pages if page.source in sources]
        body = _body_size([block for page in pages for block in page.blocks])
        if not body:
            continue
        for page in pages:
            for block in page.blocks:
                ratio = block.size / body
                bold_line = all(line.bold for line in block.lines) and len(block.lines) == 1
                is_heading = _could_be_heading(block) and (
                    ratio >= _NEEDED[page.source]
                    or (bold_line and ratio >= 0.98 and len(page.blocks) > 1 and not block.text.endswith("."))
                )
                block.kind = BlockKind.HEADING if is_heading else BlockKind.PARAGRAPH
                block.level = (1 if ratio >= 1.6 else 2 if ratio >= 1.3 else 3) if is_heading else 0
    return document
