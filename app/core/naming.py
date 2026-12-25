"""Output names that never overwrite anything."""

from __future__ import annotations

import os
import re
from pathlib import Path

SUFFIX = "_OCR"
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{n}" for n in range(1, 10)), *(f"LPT{n}" for n in range(1, 10))}


def safe_stem(name: str, limit: int = 150) -> str:
    stem = _FORBIDDEN.sub("_", name).strip(" .")[:limit].rstrip(" .") or "document"
    return f"_{stem}" if stem.split(".")[0].upper() in _RESERVED else stem


def output_names(folder: Path, stem: str, formats: list[str], attempt: int = 1) -> tuple[dict[str, Path], int]:
    """Choose one free base name for all formats of a document."""
    base = safe_stem(stem) + SUFFIX
    while True:
        name = base if attempt == 1 else f"{base} ({attempt})"
        names = {kind: folder / f"{name}.{kind}" for kind in formats}
        if not any(os.path.lexists(path) for path in names.values()):
            return names, attempt
        attempt += 1


def move_into_place(source: Path, target: Path) -> None:
    """Rename without ever replacing an existing file."""
    if os.name == "nt":
        os.rename(source, target)  # fails if the target exists
    else:
        os.link(source, target)
        os.unlink(source)
