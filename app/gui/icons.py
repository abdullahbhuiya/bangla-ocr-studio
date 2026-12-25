"""Line icons, drawn as SVG so they stay sharp at every screen scale."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from app.gui.theme import INK
from app.paths import resources_dir

_SHAPES = {
    "add_files": '<path d="M13 3H6v18h12V8z"/><path d="M13 3v5h5"/><path d="M12 11v6M9 14h6"/>',
    "add_folder": '<path d="M3 6h6l2 2h10v11H3z"/><path d="M12 11v5M9.5 13.5h5"/>',
    "remove": '<path d="M5 12h14"/>',
    "clear": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
    "update": '<path d="M19 12a7 7 0 1 1-2-5"/><path d="M17 3v4h-4"/>',
    "update_all": '<path d="M12 4v11M7.5 10.5 12 15l4.5-4.5"/><path d="M4 19h16"/>',
    "settings": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "folder": '<path d="M3 6h6l2 2h10v11H3z"/>',
    "cancel": '<path d="M6 6l12 12M18 6L6 18"/>',
    "document": '<path d="M13 3H6v18h12V8z"/><path d="M13 3v5h5"/>',
}


@lru_cache(maxsize=64)
def icon(name: str, colour: str = INK) -> QIcon:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{colour}" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{_SHAPES[name]}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    result = QIcon()
    for size in (18, 24, 36, 48):
        picture = QPixmap(QSize(size, size))
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
        result.addPixmap(picture)
    return result


def app_icon() -> QIcon:
    return QIcon(str(resources_dir() / "icons" / "app.ico"))
