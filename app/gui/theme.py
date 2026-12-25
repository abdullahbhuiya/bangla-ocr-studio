"""Colours, fonts and style of the window.

The look comes from Bengali print. Its letters hang from one line, the matra,
so a single line carries the progress across the window. Indigo stands for ink
and marigold marks the one main action.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

from app.paths import Layout, resources_dir

log = logging.getLogger("app.gui")

INK = "#1b2a4a"
INDIGO = "#2f4b8f"
INDIGO_LIGHT = "#e6ebf6"
PAPER = "#ffffff"
DESK = "#eef1f6"
RULE = "#c9d1df"
QUIET = "#55617a"
MARIGOLD = "#f2a900"
MARIGOLD_DARK = "#d99600"
LEAF = "#1a7352"
BRICK = "#b3402a"
BRICK_LIGHT = "#fbeae6"
SAND = "#fff4d6"

BENGALI_FONT = "Noto Sans Bengali"
CELL_PADDING = 6  # left and right in every table cell


def load_fonts(layout: Layout) -> None:
    """Read the bundled fonts into memory, so an update can replace the files."""
    for path in sorted(layout.fonts_dir.glob("*.ttf")):
        if QFontDatabase.addApplicationFontFromData(QByteArray(path.read_bytes())) < 0:
            log.warning("Font %s could not be loaded", path.name)


def font_families() -> list[str]:
    installed = set(QFontDatabase.families())
    wanted = ["Segoe UI", BENGALI_FONT, "Nirmala UI"]
    return [name for name in wanted if name in installed] or [QGuiApplication.font().family()]


def apply(app: QApplication, layout: Layout) -> None:
    load_fonts(layout)
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyle("Fusion")
    font = QFont(font_families())
    font.setPointSizeF(10)
    app.setFont(font)

    palette = QPalette()
    roles = QPalette.ColorRole
    for role, colour in (
        (roles.Window, DESK),
        (roles.WindowText, INK),
        (roles.Base, PAPER),
        (roles.AlternateBase, "#f6f8fb"),
        (roles.Text, INK),
        (roles.Button, PAPER),
        (roles.ButtonText, INK),
        (roles.Highlight, INDIGO),
        (roles.HighlightedText, PAPER),
        (roles.ToolTipBase, INK),
        (roles.ToolTipText, PAPER),
        (roles.PlaceholderText, QUIET),
        (roles.Link, INDIGO),
        (roles.Accent, INDIGO),
    ):
        palette.setColor(role, QColor(colour))
    for role in (roles.WindowText, roles.Text, roles.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#97a1b4"))
    app.setPalette(palette)
    app.setStyleSheet(STYLE.replace("ICONS", (resources_dir() / "icons").as_posix()))


STYLE = f"""
QWidget#header {{ background: {PAPER}; border-bottom: 1px solid {RULE}; }}
QLabel#appName {{ font-size: 13pt; font-weight: 600; color: {INK}; }}
QLabel#appVersion {{ color: {QUIET}; }}
QWidget#options {{ background: {DESK}; }}
QWidget#queuePane, QWidget#footer {{ background: {PAPER}; }}
QLabel[role="section"] {{ font-weight: 600; font-size: 10.5pt; color: {INK}; }}
QLabel[role="hint"] {{ color: {QUIET}; font-size: 9pt; }}
QLabel[role="warning"] {{ background: {SAND}; border-left: 3px solid {MARIGOLD}; padding: 6px 8px; font-size: 9pt; }}
QLabel#stateLine {{ font-weight: 600; }}
QLabel[role="error"] {{ background: {BRICK_LIGHT}; border-left: 3px solid {BRICK}; padding: 8px 10px; }}
QLabel[role="good"] {{ background: #e3f2ec; border-left: 3px solid {LEAF}; padding: 8px 10px; }}
QLabel[role="info"] {{ background: {INDIGO_LIGHT}; border-left: 3px solid {INDIGO}; padding: 8px 10px; }}

QPushButton {{
    background: {PAPER}; border: 1px solid {RULE}; border-radius: 4px; padding: 5px 12px; color: {INK};
}}
QPushButton:hover {{ border-color: {INDIGO}; background: #f7f9fd; }}
QPushButton:pressed {{ background: {INDIGO_LIGHT}; }}
QPushButton:focus {{ border: 2px solid {INDIGO}; padding: 4px 11px; }}
QPushButton:disabled {{ color: #97a1b4; background: #f4f6f9; border-color: #dfe4ec; }}
QPushButton#start {{
    background: {MARIGOLD}; border: 1px solid {MARIGOLD_DARK}; border-radius: 5px; color: {INK};
    font-size: 12.5pt; font-weight: 700; padding: 8px 26px;
}}
QPushButton#start:hover {{ background: #ffb91a; }}
QPushButton#start:pressed {{ background: {MARIGOLD_DARK}; }}
QPushButton#start:focus {{ border: 2px solid {INK}; padding: 7px 25px; }}
QPushButton#start:disabled {{ background: #f0e3c0; border-color: #e4d6ae; color: #8d8468; }}
QPushButton[role="primary"] {{ background: {INDIGO}; color: white; border-color: {INDIGO}; font-weight: 600; }}
QPushButton[role="primary"]:hover {{ background: #3a59a6; }}
QPushButton[role="primary"]:focus {{ border: 2px solid {INK}; }}
QPushButton[role="primary"]:disabled {{ background: #b9c3da; border-color: #b9c3da; color: white; }}
QPushButton[role="attention"] {{ background: {SAND}; border-color: {MARIGOLD}; font-weight: 600; }}

QTableView, QTableWidget, QPlainTextEdit, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextBrowser {{
    background: {PAPER}; border: 1px solid {RULE}; border-radius: 3px; selection-background-color: {INDIGO_LIGHT};
    selection-color: {INK};
}}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ padding: 4px 6px; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url("ICONS/chevron-down.svg"); width: 14px; height: 14px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
    border: none; width: 20px; background: transparent;
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("ICONS/chevron-up.svg"); width: 11px; height: 11px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("ICONS/chevron-down.svg"); width: 11px; height: 11px; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QTableView:focus, QPlainTextEdit:focus {{
    border: 1px solid {INDIGO};
}}
QTableView, QTableWidget {{ gridline-color: transparent; }}
QTableView::item, QTableWidget::item {{ padding: 4px {CELL_PADDING}px; border-bottom: 1px solid #edf0f5; }}
QHeaderView::section {{
    background: {PAPER}; color: {QUIET}; border: none; border-bottom: 1px solid {RULE}; padding: 6px; font-weight: 600;
}}
QRadioButton, QCheckBox {{ spacing: 8px; }}
QRadioButton:focus, QCheckBox:focus {{ color: {INDIGO}; }}
QToolTip {{ background: {INK}; color: white; border: none; padding: 5px 8px; }}
QSplitter::handle {{ background: {RULE}; }}
QScrollArea {{ border: none; background: transparent; }}
QTabWidget::pane {{ border: none; border-top: 1px solid {RULE}; }}
QTabBar::tab {{ padding: 8px 14px; color: {QUIET}; border-bottom: 3px solid transparent; background: transparent; }}
QTabBar::tab:selected {{ color: {INK}; font-weight: 600; border-bottom: 3px solid {MARIGOLD}; }}
QTabBar::tab:focus {{ color: {INDIGO}; }}
QProgressBar {{ background: {INDIGO_LIGHT}; border: none; border-radius: 2px; text-align: center; color: {INK}; }}
QProgressBar::chunk {{ background: {MARIGOLD}; border-radius: 2px; }}
QMenu {{ background: {PAPER}; border: 1px solid {RULE}; padding: 4px; }}
QMenu::item {{ padding: 6px 24px 6px 14px; }}
QMenu::item:selected {{ background: {INDIGO_LIGHT}; color: {INK}; }}
"""
