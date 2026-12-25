# PyInstaller: the small program that replaces Bangla OCR Studio while it is closed.

import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))
from scripts.config import BUILD, EXTERNAL_MODULES, UNUSED_STDLIB, version_file

updater = Analysis(
    [str(ROOT / "updater.py")],
    pathex=[str(ROOT)],
    excludes=[*EXTERNAL_MODULES, *UNUSED_STDLIB, "PySide6", "shiboken6", "cryptography", "cffi", "certifi", "packaging",
              "sqlite3", "unittest", "asyncio", "ssl", "_ssl"],
    noarchive=False,
)
exe = EXE(
    PYZ(updater.pure), updater.scripts, [], name="BanglaOCRUpdater", console=False, exclude_binaries=True, upx=False,
    icon=str(ROOT / "app" / "resources" / "icons" / "app.ico"),
    version=version_file(BUILD / "version-updater.txt", "Bangla OCR Studio updater", "BanglaOCRUpdater.exe"),
)
COLLECT(exe, updater.binaries, updater.datas, upx=False, name="updater")
