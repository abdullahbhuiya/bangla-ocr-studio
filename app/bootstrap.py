"""Prepare a process that uses the separately updateable components."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from app.paths import IS_FROZEN, IS_WINDOWS, Layout, layout


def activate_components(where: Layout | None = None) -> Layout:
    """Make OCRmyPDF, the PDF libraries and Tesseract available.

    They are kept outside the program file so that each can be updated alone.
    Development runs without a staged copy use the installed packages.
    """
    where = where or layout()
    folders = [str(p) for p in (where.pipeline_dir, where.pdf_engine_dir) if p.is_dir()]
    sys.path[:0] = [folder for folder in folders if folder not in sys.path]
    if IS_WINDOWS:
        runtime = Path(getattr(sys, "_MEIPASS", "")) if IS_FROZEN else None
        for folder in filter(None, (runtime, where.pdf_engine_dir / "pymupdf")):
            if folder.is_dir():
                os.add_dll_directory(str(folder))

    from app.ocr.tesseract import environment

    os.environ.update(environment(where))
    return where
