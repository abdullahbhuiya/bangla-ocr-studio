"""Draw the page that tests ঐ, ঔ, ঋ and ঊ, in a typeface the second model was not trained on.

    python tests/tools/make_rare_letters.py TiroBangla-Regular.ttf
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image, ImageFilter
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QImage, QPainter

DATA = Path(__file__).resolve().parent.parent / "data"


def main(font_file: str) -> None:
    app = QGuiApplication([])  # noqa: F841
    family = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(font_file))[0]
    lines = (DATA / "truth_rare_letters.txt").read_text(encoding="utf-8").splitlines()
    page = QImage(2300, 92 * len(lines) + 300, QImage.Format.Format_Grayscale8)
    page.fill(0xFFFFFFFF)
    painter = QPainter(page)
    font = QFont(family)
    font.setPixelSize(46)
    painter.setFont(font)
    for index, line in enumerate(lines):
        painter.drawText(QRect(150, 150 + 92 * index, 2050, 92), int(Qt.AlignmentFlag.AlignVCenter), line)
    painter.end()
    target = DATA / "rare_letters.png"
    page.save(str(target))
    with Image.open(target) as image:
        scan = image.convert("L").filter(ImageFilter.GaussianBlur(1.0))
        noise = Image.effect_noise(scan.size, 25)
        Image.blend(scan, noise, 0.10).quantize(16).save(target, dpi=(300, 300))


if __name__ == "__main__":
    main(sys.argv[1])
