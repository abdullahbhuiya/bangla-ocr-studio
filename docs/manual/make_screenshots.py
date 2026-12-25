"""Photograph the window for the user manual.

    python docs/manual/make_screenshots.py [font file ...]

Extra font files stand in for Segoe UI on computers without it.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_SCALE_FACTOR", "2")
place = Path(tempfile.mkdtemp(prefix="manual-"))
os.environ["BANGLA_OCR_DATA_DIR"] = str(place)

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

from app.gui import theme
from app.paths import layout

IMAGES = Path(__file__).resolve().parent / "images"
DOCUMENTS = {
    "scan_bengali.pdf": "ইউনিয়ন পরিষদ প্রতিবেদন.pdf",
    "photo_shadow.jpg": "বইয়ের পাতার ছবি.jpg",
    "mixed_tagged.pdf": "স্থানীয় সরকার প্রবন্ধ.pdf",
    "english.png": "Election notice.png",
}


def main() -> None:
    app = QApplication([])
    families = []
    for name in sys.argv[1:]:
        families += QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(name))
    if families:
        theme.font_families = lambda: [families[0], theme.BENGALI_FONT]
    where = layout()
    where.ensure_user_dirs()
    theme.apply(app, where)

    from app.gui.main_window import MainWindow
    from app.gui.settings_dialog import SettingsDialog

    def pump(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    def photograph(widget, name: str) -> None:  # type: ignore[no-untyped-def]
        pump(0.3)
        widget.grab().save(str(IMAGES / f"{name}.png"))
        print(name)

    window = MainWindow(where)
    window.set_interface_language("bn")
    window.settings.output_dir = r"C:\Users\Rahim\Documents\Bangla OCR Studio"
    window._load_options()
    window.resize(1080, 720)
    window.show()
    photograph(window, "start")

    folder = place / "নথি"
    folder.mkdir()
    for source, name in DOCUMENTS.items():
        shutil.copy(ROOT / "tests" / "data" / source, folder / name)
    window.settings.output_dir = str(place / "out")
    window.add_paths([folder / name for name in DOCUMENTS.values()])
    pump(4)
    window.settings.notify = False
    window.runner.start(window.settings.ocr_options())
    window.refresh()
    window.cancel_button.setFocus()
    while window.runner.current is None or window.runner.current.path.suffix != ".jpg" or not window.runner.page:
        pump(0.05)
    photograph(window, "running")
    while window.runner.running:
        pump(0.1)
    photograph(window, "finished")

    dialog = SettingsDialog(window, "general")
    dialog.show()
    dialog.resize(720, 500)
    photograph(dialog, "settings")
    dialog.close()
    update = window.updates.open()
    update.resize(900, 560)
    photograph(update, "updates")
    update.close()
    window.runner.stop_processes()
    shutil.rmtree(place, ignore_errors=True)


if __name__ == "__main__":
    main()
