"""Parts of the window that Qt does not provide."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QFont,
    QFontMetricsF,
    QPainter,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import QApplication, QLabel, QSizePolicy, QWidget

from app.gui import theme


class MatraProgress(QWidget):
    """Progress drawn as the line that Bengali letters hang from."""

    def __init__(self) -> None:
        super().__init__()
        self._share = 0.0
        self.setFixedHeight(7)
        self.setAccessibleName("Progress")

    def set_share(self, share: float) -> None:
        share = min(1.0, max(0.0, share))
        if share != self._share:
            self._share = share
            self.setAccessibleDescription(f"{round(share * 100)}%")
            self.update()

    @property
    def share(self) -> float:
        return self._share

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.INK))
        painter.fillRect(QRectF(0, 0, self.width() * self._share, self.height()), QColor(theme.MARIGOLD))


class DropArea(QWidget):
    """Accepts files and folders. Shows what to do while the queue is empty."""

    dropped = Signal(list)
    clicked = Signal()

    _LETTERS = "অ আ ক খ"

    def __init__(self) -> None:
        super().__init__()
        self.title = self.hint = self.more = ""
        self._over = False
        self._compact = False
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_compact(self, compact: bool) -> None:
        self._compact = compact
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed if compact else QSizePolicy.Policy.Expanding
        )
        self.updateGeometry()
        self.update()

    def set_texts(self, title: str, hint: str, more: str) -> None:
        self.title, self.hint, self.more = title, hint, more
        self.setAccessibleName(title)
        self.setAccessibleDescription(hint)
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(400, 44 if self._compact else 210)

    def minimumSizeHint(self) -> QSize:
        return QSize(200, 40 if self._compact else 96)

    # -- mouse, keyboard and drops -----------------------------------------

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()
            self._over = True
            self.update()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._over = False
        self.update()

    def dropEvent(self, event: QDropEvent) -> None:
        self._over = False
        self.update()
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.dropped.emit(paths)

    # -- drawing -----------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.fillRect(area, QColor(theme.SAND if self._over else "#f7f9fc"))
        edge = QPen(QColor(theme.INDIGO if self.hasFocus() else theme.RULE), 1.4, Qt.PenStyle.DashLine)
        painter.setPen(edge)
        painter.drawRect(area)
        if self._compact or self.height() < 120:
            self._text(painter, area, self.more if self._compact else self.title, 10, theme.INK)
            return
        self._draw_letters(painter, area)

    def _text(self, painter: QPainter, area: QRectF, text: str, size: float, colour: str, weight=QFont.Weight.Normal) -> None:  # type: ignore[no-untyped-def]
        font = QFont(self.font())
        font.setPointSizeF(size)
        font.setWeight(weight)
        painter.setFont(font)
        painter.setPen(QColor(colour))
        flags = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap
        painter.drawText(area, int(flags), text)

    def _draw_letters(self, painter: QPainter, area: QRectF) -> None:
        """A line of large letters, joined by the matra that runs on past them."""
        room = area.height()
        show_letters = room >= 175
        block = 158 if show_letters else 80
        top = area.top() + (room - block) / 2
        if show_letters:
            font = QFont(theme.BENGALI_FONT)
            font.setPixelSize(58)
            font.setWeight(QFont.Weight.Medium)
            painter.setFont(font)
            colour = QColor(theme.MARIGOLD_DARK if self._over else theme.INDIGO)
            colour.setAlphaF(1.0 if self._over else 0.32)
            painter.setPen(colour)
            metrics = QFontMetricsF(font)
            shape = metrics.tightBoundingRect("ক")
            width = metrics.horizontalAdvance(self._LETTERS)
            left, base = area.center().x() - width / 2, top + 58
            painter.drawText(QPointF(left, base), self._LETTERS)
            matra = QRectF(area.left(), base + shape.top(), left - area.left(), font.pixelSize() * 0.085)
            painter.fillRect(matra, colour)
            matra.moveLeft(left + width)
            matra.setRight(area.right())
            painter.fillRect(matra, colour)
            top += 78
        margin = min(48.0, area.width() * 0.06)
        inside = area.adjusted(margin, 0, -margin, 0)
        title = QRectF(inside.left(), top, inside.width(), 32)
        self._text(painter, title, self.title, 13, theme.INK, QFont.Weight.DemiBold)
        hint = QRectF(inside.left(), top + 32, inside.width(), 44)
        self._text(painter, hint, self.hint, 9.5, theme.QUIET)


def caption(text: str) -> str:
    """Button and tab text: an ampersand would otherwise mark a shortcut key."""
    return text.replace("&", "&&")


def section(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "section")
    return label


def hint(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "hint")
    label.setWordWrap(True)
    return label


class Banner(QLabel):
    """A message inside the window. ``kind`` is good, info, warning or error."""

    def __init__(self) -> None:
        super().__init__()
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.hide()

    def show_message(self, text: str, kind: str = "info") -> None:
        self.setProperty("role", kind)
        self.style().unpolish(self)
        self.style().polish(self)
        QApplication.sendEvent(self, QEvent(QEvent.Type.StyleChange))  # or the first message has no margins
        self.setText(text)
        self.setVisible(bool(text))
