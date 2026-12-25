"""Shared by the tests: expected texts and error rates."""

from __future__ import annotations

import re
from pathlib import Path

from app.core.bengali import normalize

DATA = Path(__file__).resolve().parent / "data"


def truth(*names: str) -> str:
    """Expected text without the heading marks."""
    parts = [(DATA / f"truth_{name}.txt").read_text(encoding="utf-8") for name in names]
    return squeeze(re.sub(r"^#+ ", "", "\n".join(parts), flags=re.MULTILINE))


def squeeze(text: str) -> str:
    text = re.sub(r"^--- পৃষ্ঠা .* ---$", " ", text.lstrip("\ufeff"), flags=re.MULTILINE)
    return re.sub(r"\s+", " ", normalize(text)).strip()


def error_rate(expected: str, found: str) -> float:
    """Character error rate: edits needed, divided by the expected length."""
    previous = list(range(len(found) + 1))
    for i, a in enumerate(expected, 1):
        current = [i]
        for j, b in enumerate(found, 1):
            current.append(min(previous[j] + 1, current[-1] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1] / max(1, len(expected))


def pdf_text(path: Path) -> list[str]:
    import pymupdf

    with pymupdf.open(path) as pdf:
        return [page.get_text() for page in pdf]
