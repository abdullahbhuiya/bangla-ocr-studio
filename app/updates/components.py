"""The updateable parts of the program and the files each one owns.

This table is compiled into the program. An update can only ever touch the
paths listed here, whatever its manifest or archive says.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

APP = "app"
TESSERACT = "tesseract"
PIPELINE = "ocr-pipeline"
PDF_ENGINE = "pdf-engine"
FONTS = "fonts"

_MODEL_ID = re.compile(r"model-([a-z]{3}(?:_[a-z]{3,8})?)")


@dataclass(frozen=True, slots=True)
class Component:
    id: str
    group: str  # which "Update ..." button covers it
    order: int  # installed from low to high
    paths: tuple[str, ...]
    needs_restart: bool = False


_FIXED = {
    c.id: c
    for c in (
        Component(FONTS, "support", 10, ("components/fonts",)),
        Component(
            TESSERACT,
            "tesseract",
            20,
            (
                "components/tesseract",
                "components/tessdata/configs",
                "components/tessdata/tessconfigs",
                "components/tessdata/pdf.ttf",
            ),
        ),
        Component(PDF_ENGINE, "support", 40, ("components/pdf-engine",)),
        Component(PIPELINE, "pipeline", 50, ("components/ocr-pipeline",)),
        Component(
            APP,
            "app",
            90,
            (
                "_internal",
                "updater",
                "docs",
                "LICENSES",
                "LICENSE.txt",
                "THIRD_PARTY_NOTICES.txt",
                "app_config.json",
                "BanglaOCRWorker.exe",
                "BanglaOCRStudio.exe",
            ),
            needs_restart=True,
        ),
    )
}

GROUPS = ("app", "tesseract", "models", "pipeline", "support")


def component(component_id: str) -> Component:
    """Look up a component. Raises ``KeyError`` for an unknown id."""
    if component_id in _FIXED:
        return _FIXED[component_id]
    match = _MODEL_ID.fullmatch(component_id)
    if match:
        return Component(component_id, "models", 30, (f"components/tessdata/{match.group(1)}.traineddata",))
    raise KeyError(component_id)


def is_known(component_id: str) -> bool:
    try:
        component(component_id)
    except KeyError:
        return False
    return True


def model_language(component_id: str) -> str | None:
    match = _MODEL_ID.fullmatch(component_id)
    return match.group(1) if match else None


def owns(component_id: str, path: str) -> bool:
    """Whether a relative path with forward slashes belongs to a component."""
    return any(path == root or path.startswith(f"{root}/") for root in component(component_id).paths)


def display_order(component_id: str) -> tuple[int, str]:
    rank = {APP: 0, TESSERACT: 1, "model-ben": 2, "model-eng": 3, "model-osd": 5, PIPELINE: 6, PDF_ENGINE: 7, FONTS: 8}
    return rank.get(component_id, 4), component_id
