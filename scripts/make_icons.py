"""Draw the program icon and the pictures of the setup program.

The icon is a page whose letter hangs from a marigold matra line.
"""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter, QPainterPath, QPolygonF

from app.gui import theme

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def draw(size: int) -> QImage:
    picture = QImage(size, size, QImage.Format.Format_ARGB32)
    picture.fill(Qt.GlobalColor.transparent)
    p = QPainter(picture)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    p.scale(size / 256, size / 256)
    p.setPen(Qt.PenStyle.NoPen)
    page = QPainterPath()
    page.addRoundedRect(QRectF(22, 8, 212, 240), 22, 22)
    p.fillPath(page, QColor(theme.INDIGO))
    fold = QPolygonF([QPointF(176, 8), QPointF(234, 66), QPointF(176, 66)])
    if size >= 32:
        p.setBrush(QColor(theme.INK))
        p.drawPolygon(fold)
    p.fillRect(QRectF(22, 84, 212, 22 if size >= 32 else 30), QColor(theme.MARIGOLD))
    font = QFont(theme.BENGALI_FONT)
    font.setPixelSize(178)
    font.setWeight(QFont.Weight.Bold)
    letter = QPainterPath()
    letter.addText(0, 0, font, "অ")
    box = letter.boundingRect()
    letter.translate(128 - box.center().x(), 82 - box.top())
    p.fillPath(letter, QColor("white"))
    p.fillRect(QRectF(22, 84, 212, 22 if size >= 32 else 30), QColor(theme.MARIGOLD))
    p.end()
    return picture


def draw_panel(width: int, height: int) -> QImage:
    """The tall picture on the last page of the setup program."""
    picture = QImage(width, height, QImage.Format.Format_ARGB32)
    picture.fill(QColor(theme.INDIGO))
    p = QPainter(picture)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    p.scale(width / 164, width / 164)
    p.setPen(Qt.PenStyle.NoPen)
    font = QFont(theme.BENGALI_FONT)
    font.setPixelSize(56)
    font.setWeight(QFont.Weight.Bold)
    word = QPainterPath()
    word.addText(0, 0, font, "বাংলা")
    line = QPainterPath()
    line.addText(0, 0, font, "া")  # its top is the matra line
    word.translate(16 - word.boundingRect().left(), 116 - line.boundingRect().top())
    p.fillPath(word, QColor("white"))
    p.fillRect(QRectF(0, 113, 164, 8), QColor(theme.MARIGOLD))
    font.setPixelSize(17)
    font.setWeight(QFont.Weight.Medium)
    p.setFont(font)
    p.setPen(QColor("white"))
    p.drawText(QPointF(17, 196), "OCR Studio")
    p.end()
    return picture


def main() -> None:
    app = QGuiApplication([])  # noqa: F841
    for face in ("Regular", "Bold"):
        QFontDatabase.addApplicationFont(str(ROOT / "resources" / "fonts" / f"NotoSansBengali-{face}.ttf"))
    folder = ROOT / "app" / "resources" / "icons"
    folder.mkdir(parents=True, exist_ok=True)
    images = []
    for size in SIZES:
        buffer = QBuffer()
        buffer.open(QBuffer.OpenModeFlag.WriteOnly)
        draw(size).save(buffer, "PNG")
        images.append(bytes(buffer.data()))
    header = struct.pack("<HHH", 0, 1, len(SIZES))
    offset, entries = 6 + 16 * len(SIZES), b""
    for size, data in zip(SIZES, images):
        side = size % 256
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    (folder / "app.ico").write_bytes(header + entries + b"".join(images))
    draw(256).save(str(folder / "app.png"))
    pictures = ROOT / "installer" / "images"
    pictures.mkdir(exist_ok=True)
    for scale in (100, 150, 200, 250):
        draw(58 * scale // 100).save(str(pictures / f"small-{scale}.png"))
        draw_panel(164 * scale // 100, 314 * scale // 100).save(str(pictures / f"panel-{scale}.png"))


if __name__ == "__main__":
    main()
