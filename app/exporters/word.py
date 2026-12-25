"""Editable Word documents with fonts set for Bengali."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import docx
from docx.enum.text import WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from app.core.models import BlockKind, DocumentContent
from app.version import APP_NAME

_ILLEGAL_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_FONT_SLOTS = ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia")
_THEME_SLOTS = ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme")
_HEADING_SIZES = {1: 1.6, 2: 1.3, 3: 1.12}


def _child(parent: Any, tag: str) -> Any:
    found = parent.find(qn(tag))
    if found is None:
        found = OxmlElement(tag)
        parent.append(found)
    return found


def _set_font(style: Any, name: str, size: float, *, bold: bool | None = None) -> None:
    """Word keeps separate settings for Bengali ("complex script") text."""
    style.font.name = name
    style.font.size = Pt(size)
    if bold is not None:
        style.font.bold = bold
    properties = style.element.get_or_add_rPr()
    fonts = properties.get_or_add_rFonts()
    for slot in _FONT_SLOTS:
        fonts.set(qn(slot), name)
    for slot in _THEME_SLOTS:
        fonts.attrib.pop(qn(slot), None)
    _child(properties, "w:szCs").set(qn("w:val"), str(round(size * 2)))
    if bold is not None:
        _child(properties, "w:bCs").set(qn("w:val"), "1" if bold else "0")
    language = _child(properties, "w:lang")
    language.set(qn("w:val"), "en-US")
    language.set(qn("w:bidi"), "bn-BD")


def _in_schema_order(properties: Any) -> None:
    order = [
        "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike", "dstrike", "outline", "shadow",
        "emboss", "imprint", "noProof", "snapToGrid", "vanish", "webHidden", "color", "spacing", "w", "kern",
        "position", "sz", "szCs", "highlight", "u", "effect", "bdr", "shd", "fitText", "vertAlign", "rtl", "cs",
        "em", "lang", "eastAsianLayout", "specVanish", "oMath",
    ]  # fmt: skip
    rank = {qn(f"w:{name}"): index for index, name in enumerate(order)}
    children = sorted(properties, key=lambda child: rank.get(child.tag, len(order)))
    for child in children:
        properties.remove(child)
    properties.extend(children)


def write_docx(document: DocumentContent, target: Path, *, font: str = "Nirmala UI", size: float = 12.0) -> None:
    output = docx.Document()
    styles = output.styles
    _set_font(styles["Normal"], font, size)
    styles["Normal"].paragraph_format.space_after = Pt(size * 0.6)
    styles["Normal"].paragraph_format.line_spacing = 1.25
    for level, factor in _HEADING_SIZES.items():
        _set_font(styles[f"Heading {level}"], font, round(size * factor, 1), bold=True)
    for name in ("Normal", *(f"Heading {level}" for level in _HEADING_SIZES)):
        _in_schema_order(styles[name].element.rPr)

    section = output.sections[0]
    section.page_width, section.page_height = Pt(595.3), Pt(841.9)  # A4

    first = True
    for page in document.pages:
        if not first:
            output.paragraphs[-1].add_run().add_break(WD_BREAK.PAGE) if output.paragraphs else output.add_page_break()
        first = False
        for block in page.blocks:
            text = _ILLEGAL_XML.sub("", block.text)
            if block.kind is BlockKind.HEADING:
                output.add_heading(text, level=block.level)
            else:
                output.add_paragraph(text)
        if not page.blocks:
            output.add_paragraph("")

    properties = output.core_properties
    properties.title = document.title[:250]
    properties.author = APP_NAME
    properties.language = "bn-BD"
    properties.comments = ""
    output.save(str(target))
