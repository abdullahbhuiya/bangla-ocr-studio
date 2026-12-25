# PyInstaller: the window and the OCR process, sharing one runtime folder.
#
# OCRmyPDF ships a PyInstaller hook that freezes it into the program file. It is
# deliberately not used: OCRmyPDF, the PDF libraries and Tesseract live in
# components/, so that each can be updated without replacing the program.

import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))
from PyInstaller.utils.hooks import collect_submodules
from scripts.config import BUILD, EXTERNAL_MODULES, UNUSED_STDLIB, standard_library, version_file

ICON = str(ROOT / "app" / "resources" / "icons" / "app.ico")
RESOURCES = [(str(ROOT / "app" / "resources"), "app/resources")]
UNUSED_QT = ["PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtOpenGL", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtXml"]

window = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    datas=RESOURCES,
    hiddenimports=["PySide6.QtSvg", "PySide6.QtNetwork"],
    excludes=[*EXTERNAL_MODULES, *UNUSED_STDLIB, *UNUSED_QT],
    noarchive=False,
)
worker = Analysis(
    [str(ROOT / "worker.py")],
    pathex=[str(ROOT)],
    datas=RESOURCES,
    hiddenimports=[*standard_library(), *(m for m in collect_submodules("app") if not m.startswith(("app.gui", "app.main")))],
    excludes=[*EXTERNAL_MODULES, *UNUSED_STDLIB, "PySide6", "shiboken6", "cryptography", "cffi", "certifi", "packaging"],
    noarchive=False,
)

SKIP = ("opengl32sw.dll", "qt6quick", "qt6qml", "qt6pdf", "qt6virtualkeyboard", "qt6opengl", "d3dcompiler")
KEEP_PLUGINS = ("platforms/qwindows", "platforms/qoffscreen", "styles/", "iconengines/qsvgicon", "imageformats/qsvg",
                "imageformats/qico")


def needed(entry):
    name = entry[0].replace("\\", "/").lower()
    if any(part in name for part in SKIP) or "/translations/" in name:
        return False
    if "/plugins/" in name:
        return any(part in name for part in KEEP_PLUGINS)
    return True


for analysis in (window, worker):
    analysis.binaries = [entry for entry in analysis.binaries if needed(entry)]
    analysis.datas = [entry for entry in analysis.datas if needed(entry)]

common = {"exclude_binaries": True, "icon": ICON, "upx": False, "contents_directory": "_internal"}
window_exe = EXE(
    PYZ(window.pure), window.scripts, [], name="BanglaOCRStudio", console=False,
    version=version_file(BUILD / "version-window.txt", "Bangla OCR Studio", "BanglaOCRStudio.exe"), **common,
)
worker_exe = EXE(
    PYZ(worker.pure), worker.scripts, [], name="BanglaOCRWorker", console=True,
    version=version_file(BUILD / "version-worker.txt", "Bangla OCR Studio OCR process", "BanglaOCRWorker.exe"), **common,
)
COLLECT(
    window_exe, worker_exe, window.binaries, window.datas, worker.binaries, worker.datas,
    upx=False, name="BanglaOCRStudio",
)
