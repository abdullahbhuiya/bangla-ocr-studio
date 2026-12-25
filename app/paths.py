"""Where everything lives, resolved from the running program.

Nothing here depends on the machine the program was built on. An installed
copy looks like this::

    BanglaOCRStudio.exe        the window
    BanglaOCRWorker.exe        OCR process and command line
    app_config.json            publisher settings (update address, source link)
    component-registry.json    installed component versions
    _internal/                 Python runtime, Qt, application modules
    updater/                   helper that replaces the program itself
    components/
        tesseract/             tesseract.exe and its DLLs
        tessdata/              ben, eng, osd models and Tesseract configs
        ocr-pipeline/          OCRmyPDF and its Python dependencies
        pdf-engine/            pypdfium2 and PyMuPDF
        fonts/                 Noto Sans Bengali
"""

from __future__ import annotations

import os
import platform
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.version import APP_ID

IS_WINDOWS = sys.platform == "win32"
IS_FROZEN = bool(getattr(sys, "frozen", False))
EXE = ".exe" if IS_WINDOWS else ""

GUI_EXE = f"BanglaOCRStudio{EXE}"
WORKER_EXE = f"BanglaOCRWorker{EXE}"
UPDATER_EXE = f"BanglaOCRUpdater{EXE}"
PORTABLE_MARKER = "portable.flag"


def system_name() -> str:
    """The system, and whether it only imitates Windows."""
    name = platform.platform()
    if IS_WINDOWS:
        import ctypes

        ask = getattr(ctypes.windll.ntdll, "wine_get_version", None)
        if ask is not None:
            ask.restype = ctypes.c_char_p
            name += f" imitated by Wine {ask().decode()}"
    return name


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name)
    return Path(value) if value else None


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Layout:
    """All locations the program uses."""

    app_dir: Path
    config_dir: Path
    data_dir: Path
    portable: bool = False

    # installed, read-only at run time
    @property
    def components(self) -> Path:
        return self.app_dir / "components"

    @property
    def tesseract_dir(self) -> Path:
        return self.components / "tesseract"

    @property
    def tesseract_exe(self) -> Path:
        return self.tesseract_dir / f"tesseract{EXE}"

    @property
    def tessdata_dir(self) -> Path:
        return self.components / "tessdata"

    @property
    def pipeline_dir(self) -> Path:
        return self.components / "ocr-pipeline"

    @property
    def pdf_engine_dir(self) -> Path:
        return self.components / "pdf-engine"

    @property
    def fonts_dir(self) -> Path:
        return self.components / "fonts"

    @property
    def registry_file(self) -> Path:
        return self.app_dir / "component-registry.json"

    @property
    def app_config_file(self) -> Path:
        return self.app_dir / "app_config.json"

    @property
    def updater_dir(self) -> Path:
        return self.app_dir / "updater"

    @property
    def licenses_dir(self) -> Path:
        return self.app_dir / "LICENSES"

    # per user
    @property
    def settings_file(self) -> Path:
        return self.config_dir / "settings.json"

    @property
    def history_file(self) -> Path:
        return self.config_dir / "history.jsonl"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def work_dir(self) -> Path:
        return self.data_dir / "work"

    @property
    def updates_dir(self) -> Path:
        return self.data_dir / "updates"

    def ensure_user_dirs(self) -> None:
        for path in (self.config_dir, self.logs_dir, self.work_dir, self.updates_dir):
            path.mkdir(parents=True, exist_ok=True)


def resources_dir() -> Path:
    """Icons, translations and samples that ship inside the program."""
    return Path(__file__).resolve().parent / "resources"


def _find_app_dir() -> Path:
    if IS_FROZEN:
        return Path(sys.executable).resolve().parent
    return _env_path("BOS_APP_DIR") or _project_root() / "build" / "stage"


def _user_dirs(app_dir: Path) -> tuple[Path, Path, bool]:
    override = _env_path("BANGLA_OCR_DATA_DIR")
    if override:
        return override / "config", override / "data", False
    if (app_dir / PORTABLE_MARKER).exists():
        base = app_dir / "UserData"
        return base / "config", base / "data", True
    if IS_WINDOWS:
        home = Path.home()
        roaming = _env_path("APPDATA") or home / "AppData" / "Roaming"
        local = _env_path("LOCALAPPDATA") or home / "AppData" / "Local"
        return roaming / APP_ID, local / APP_ID, False
    base = Path.home()
    return base / ".config" / APP_ID, base / ".local" / "share" / APP_ID, False


@lru_cache(maxsize=1)
def layout() -> Layout:
    app_dir = _find_app_dir()
    config_dir, data_dir, portable = _user_dirs(app_dir)
    return Layout(app_dir, config_dir, data_dir, portable)


def worker_command(where: Layout | None = None) -> list[str]:
    """Command that starts the OCR worker process."""
    where = where or layout()
    if IS_FROZEN:
        return [str(where.app_dir / WORKER_EXE)]
    return [sys.executable, "-X", "utf8", str(_project_root() / "worker.py")]


def is_ascii(path: Path | str) -> bool:
    return str(path).isascii()
