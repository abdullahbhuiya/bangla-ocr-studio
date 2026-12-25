"""The user's choices, kept in one JSON file."""

from __future__ import annotations

import json
import locale
import logging
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from app.core.jobs import FORMATS, MODES, OcrOptions
from app.i18n import LANGUAGES
from app.paths import Layout
from app.updates.manifest import CHANNELS

log = logging.getLogger("app.settings")


def _starting_language(layout: Layout) -> str:
    """The language chosen in the installer, or else Windows' own."""
    try:
        chosen = json.loads((layout.app_dir / "install.json").read_text(encoding="utf-8")).get("language")
        if chosen in LANGUAGES:
            return chosen
    except (OSError, ValueError, AttributeError):
        pass
    system = (locale.getlocale()[0] or "").lower()
    return "en" if system and not system.startswith(("bn", "bengali", "bangla")) and layout.portable else "bn"


@dataclass
class Settings:
    language: str = "bn"
    languages: list[str] = field(default_factory=lambda: ["ben", "eng"])
    mode: str = "smart"
    formats: list[str] = field(default_factory=lambda: list(FORMATS))
    save_beside: bool = False
    output_dir: str = ""
    auto_rotate: bool = True
    straighten: bool = False
    even_lighting: bool = True
    strong_cleaning: bool = False
    read_twice: bool = True
    parallel_pages: int = 0
    page_markers: bool = True
    join_lines: bool = False
    txt_bom: bool = False
    docx_font: str = "Nirmala UI"
    docx_size: float = 12.0
    notify: bool = True
    open_when_done: bool = False
    auto_check: bool = True
    channel: str = "stable"
    manifest_url: str = ""
    last_check: str = ""
    window: str = ""

    def ocr_options(self) -> OcrOptions:
        enhance = "strong" if self.strong_cleaning else "auto" if self.even_lighting else "off"
        return OcrOptions(
            languages=list(self.languages),
            mode=self.mode,
            formats=[kind for kind in FORMATS if kind in self.formats],
            output_dir=None if self.save_beside else self.output_dir,
            auto_rotate=self.auto_rotate,
            straighten=self.straighten,
            enhance=enhance,
            read_twice=self.read_twice,
            parallel_pages=self.parallel_pages,
            page_markers=self.page_markers,
            join_lines=self.join_lines,
            txt_bom=self.txt_bom,
            docx_font=self.docx_font,
            docx_size=self.docx_size,
        )


_ALLOWED: dict[str, tuple[Any, ...]] = {"language": tuple(LANGUAGES), "mode": MODES, "channel": CHANNELS}


class SettingsStore:
    def __init__(self, layout: Layout) -> None:
        self.path: Path = layout.settings_file
        self.values = self._load(layout)

    def _load(self, layout: Layout) -> Settings:
        settings = Settings(language=_starting_language(layout))
        documents = Path(os.environ.get("USERPROFILE") or Path.home()) / "Documents"
        settings.output_dir = str((documents if documents.is_dir() else Path.home()) / "Bangla OCR Studio")
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(stored, dict):
                raise ValueError("not a settings file")
        except FileNotFoundError:
            return settings
        except (OSError, ValueError):
            log.warning("The settings file could not be read and was set aside", exc_info=True)
            try:
                os.replace(self.path, self.path.with_suffix(".damaged"))
            except OSError:
                pass
            return settings
        for item in fields(Settings):
            value, default = stored.get(item.name), getattr(settings, item.name)
            if type(value) is not type(default) or value not in _ALLOWED.get(item.name, (value,)):
                continue
            setattr(settings, item.name, value)
        settings.formats = [kind for kind in settings.formats if kind in FORMATS]
        settings.languages = [str(code) for code in settings.languages] or ["ben", "eng"]
        return settings

    def save(self) -> None:
        temporary = self.path.with_suffix(".new")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(asdict(self.values), ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError:
            log.warning("The settings could not be saved", exc_info=True)


