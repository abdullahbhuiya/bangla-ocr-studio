"""What the window asks the OCR process to do, and what it reports back."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Self

PDF_SUFFIXES = (".pdf",)
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")
SUPPORTED_SUFFIXES = PDF_SUFFIXES + IMAGE_SUFFIXES

FORMATS = ("pdf", "txt", "md", "docx")
MODES = ("smart", "force")
ENHANCE = ("auto", "strong", "off")


class _Serializable:
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)  # type: ignore[call-overload]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        known = {f.name for f in fields(cls)}  # type: ignore[arg-type]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class OcrOptions(_Serializable):
    languages: list[str] = field(default_factory=lambda: ["ben", "eng"])
    mode: str = "smart"
    formats: list[str] = field(default_factory=lambda: list(FORMATS))
    output_dir: str | None = None  # None saves beside the original
    auto_rotate: bool = True
    straighten: bool = False
    enhance: str = "auto"
    read_twice: bool = True  # Bengali pages, with a second model
    parallel_pages: int = 0  # 0 uses one per processor core
    page_timeout: int = 900
    page_markers: bool = True
    join_lines: bool = False
    txt_bom: bool = False
    docx_font: str = "Nirmala UI"
    docx_size: float = 12.0

    def validate(self) -> None:
        if not self.languages:
            raise ValueError("Choose at least one language.")
        if self.mode not in MODES:
            raise ValueError(f"Unknown OCR mode: {self.mode}")
        if self.enhance not in ENHANCE:
            raise ValueError(f"Unknown enhancement: {self.enhance}")
        unknown = set(self.formats) - set(FORMATS)
        if unknown or not self.formats:
            raise ValueError("Choose at least one output format.")


@dataclass
class DocumentResult(_Serializable):
    source: str
    outputs: dict[str, str] = field(default_factory=dict)
    pages: int = 0
    pages_read: int = 0  # read with OCR
    pages_kept: int = 0  # text already in the file
    pages_failed: list[int] = field(default_factory=list)
    confidence: float | None = None
    characters: int = 0
    seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_SUFFIXES


def is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_SUFFIXES
