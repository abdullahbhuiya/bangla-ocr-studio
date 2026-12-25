"""The main window."""

from __future__ import annotations

import logging
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QItemSelectionModel, QPoint, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QCloseEvent, QColor, QDesktopServices, QKeySequence, QShortcut, QTextCharFormat
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSplitter,
    QSystemTrayIcon,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from app.config import load_config
from app.core.history import History
from app.core.jobs import FORMATS, SUPPORTED_SUFFIXES
from app.gui import theme
from app.gui.controller import QueueRunner
from app.gui.icons import app_icon, icon
from app.gui.queue import Entry, QueueModel, State, find_files
from app.gui.updates import UpdateController
from app.gui.widgets import Banner, DropArea, MatraProgress, caption, hint, section
from app.i18n import LANGUAGES, Translator
from app.paths import Layout
from app.settings.store import SettingsStore
from app.version import APP_NAME, APP_VERSION

log = logging.getLogger("app.gui")

_LEVEL_COLOURS = {"good": theme.LEAF, "warning": "#8a5a00", "error": theme.BRICK, "detail": theme.QUIET}
_NARROW = 980


class MainWindow(QMainWindow):
    def __init__(self, layout: Layout) -> None:
        super().__init__()
        self.places = layout
        self.store = SettingsStore(layout)
        self.settings = self.store.values
        self.translate = Translator(self.settings.language)
        self.config = load_config(layout)
        self.history = History(layout.history_file)
        self.model = QueueModel(self.translate)
        self.runner = QueueRunner(layout, self.model, self.history)
        self.updates = UpdateController(self)
        self._messages: list[tuple[datetime, str, dict[str, Any], str]] = []
        self._tray: QSystemTrayIcon | None = None
        self._finish_text = ""

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.setAcceptDrops(True)
        self._build()
        self._load_options()
        self._connect()
        self.retranslate()
        self._place_window()
        self.add_files_button.setFocus()

    # -- construction ------------------------------------------------------

    def _build(self) -> None:
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._build_header())
        self.banner = Banner()
        column.addWidget(self.banner)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(1)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self._build_queue())
        self.splitter.addWidget(self._build_options())
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        column.addWidget(self.splitter, 1)
        column.addWidget(self._build_footer())  # outside every scroll area, so it is always visible
        self.setCentralWidget(body)
        self.setMinimumSize(660, 340)

    def _build_header(self) -> QWidget:
        header = QWidget()
        header.setObjectName("header")
        row = QHBoxLayout(header)
        row.setContentsMargins(14, 8, 14, 8)
        row.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(QSize(28, 28)))
        self.name_label = QLabel(APP_NAME)
        self.name_label.setObjectName("appName")
        self.version_label = QLabel(APP_VERSION)
        self.version_label.setObjectName("appVersion")
        self.check_button = QPushButton(icon("update"), "")
        self.update_button = QPushButton(icon("update_all"), "")
        self.settings_button = QPushButton(icon("settings"), "")
        self.language_box = QComboBox()
        for code, name in LANGUAGES.items():
            self.language_box.addItem(name, code)
        row.addWidget(logo)
        row.addWidget(self.name_label)
        row.addWidget(self.version_label)
        row.addStretch(1)
        for widget in (self.check_button, self.update_button, self.settings_button, self.language_box):
            row.addWidget(widget)
        return header

    def _build_queue(self) -> QWidget:
        pane = QWidget()
        pane.setObjectName("queuePane")
        column = QVBoxLayout(pane)
        column.setContentsMargins(14, 12, 14, 10)
        column.setSpacing(8)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.add_files_button = QPushButton(icon("add_files"), "")
        self.add_folder_button = QPushButton(icon("add_folder"), "")
        self.remove_button = QPushButton(icon("remove"), "")
        self.clear_button = QPushButton(icon("clear"), "")
        buttons.addWidget(self.add_files_button)
        buttons.addWidget(self.add_folder_button)
        buttons.addStretch(1)
        buttons.addWidget(self.remove_button)
        buttons.addWidget(self.clear_button)
        column.addLayout(buttons)

        self.drop = DropArea()
        column.addWidget(self.drop)

        self.lower = QSplitter(Qt.Orientation.Vertical)
        self.lower.setHandleWidth(5)
        self.lower.setChildrenCollapsible(True)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setMinimumSectionSize(50)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column_index, width in ((1, 64), (2, 70), (3, 230)):
            header.setSectionResizeMode(column_index, QHeaderView.ResizeMode.Interactive)
            header.resizeSection(column_index, width)
        self.lower.addWidget(self.table)

        activity = QWidget()
        activity_column = QVBoxLayout(activity)
        activity_column.setContentsMargins(0, 4, 0, 0)
        activity_column.setSpacing(4)
        self.activity_label = section()
        self.activity = QPlainTextEdit()
        self.activity.setReadOnly(True)
        self.activity.setMaximumBlockCount(3000)
        self.activity.setMinimumHeight(48)
        activity_column.addWidget(self.activity_label)
        activity_column.addWidget(self.activity)
        self.lower.addWidget(activity)
        self.lower.setStretchFactor(0, 3)
        self.lower.setStretchFactor(1, 1)
        self.lower.setSizes([300, 130])
        column.addWidget(self.lower, 1)
        pane.setMinimumWidth(340)
        return pane

    def _build_options(self) -> QWidget:
        inside = QWidget()
        inside.setObjectName("options")
        column = QVBoxLayout(inside)
        column.setContentsMargins(16, 12, 16, 14)
        column.setSpacing(5)

        self.language_title = section()
        self.document_language = QComboBox()
        column.addWidget(self.language_title)
        column.addWidget(self.document_language)
        column.addSpacing(8)

        self.mode_title = section()
        self.smart_button, self.force_button = QRadioButton(), QRadioButton()
        self.smart_hint, self.force_hint = hint(), hint()
        self.force_warning = hint()
        self.force_warning.setProperty("role", "warning")
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.smart_button)
        self.mode_group.addButton(self.force_button)
        column.addWidget(self.mode_title)
        for button, text in ((self.smart_button, self.smart_hint), (self.force_button, self.force_hint)):
            column.addWidget(button)
            text.setContentsMargins(24, 0, 0, 2)
            column.addWidget(text)
        column.addWidget(self.force_warning)
        column.addSpacing(8)

        self.format_title = section()
        self.format_boxes = {kind: QCheckBox() for kind in FORMATS}
        column.addWidget(self.format_title)
        for box in self.format_boxes.values():
            column.addWidget(box)
        column.addSpacing(8)

        self.output_title = section()
        self.beside_button, self.folder_button = QRadioButton(), QRadioButton()
        self.output_group = QButtonGroup(self)
        self.output_group.addButton(self.beside_button)
        self.output_group.addButton(self.folder_button)
        self.folder_edit = QLineEdit()
        self.folder_choose = QPushButton()
        folder_row = QGridLayout()
        folder_row.setContentsMargins(24, 0, 0, 0)
        folder_row.addWidget(self.folder_edit, 0, 0)
        folder_row.addWidget(self.folder_choose, 0, 1)
        folder_row.setColumnStretch(0, 1)
        column.addWidget(self.output_title)
        column.addWidget(self.folder_button)
        column.addLayout(folder_row)
        column.addWidget(self.beside_button)
        column.addSpacing(8)

        self.cleanup_title = section()
        self.rotate_box, self.straighten_box, self.strong_box = QCheckBox(), QCheckBox(), QCheckBox()
        column.addWidget(self.cleanup_title)
        for box in (self.rotate_box, self.straighten_box, self.strong_box):
            column.addWidget(box)
        column.addStretch(1)

        self.options_scroll = QScrollArea()
        self.options_scroll.setWidget(inside)
        self.options_scroll.setWidgetResizable(True)
        self.options_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.options_scroll.setMinimumWidth(292)
        self.options_scroll.setMaximumWidth(420)
        self.options_widget = inside
        return self.options_scroll

    def _build_footer(self) -> QWidget:
        footer = QWidget()
        footer.setObjectName("footer")
        column = QVBoxLayout(footer)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.matra = MatraProgress()
        column.addWidget(self.matra)
        row = QHBoxLayout()
        row.setContentsMargins(14, 8, 14, 10)
        row.setSpacing(8)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.state_label = QLabel()
        self.state_label.setObjectName("stateLine")
        self.count_label = hint()
        self.count_label.setWordWrap(False)
        for label in (self.state_label, self.count_label):
            label.setMinimumWidth(60)
            texts.addWidget(label)
        row.addLayout(texts, 1)
        self.open_button = QPushButton(icon("folder"), "")
        self.cancel_button = QPushButton(icon("cancel"), "")
        self.start_button = QPushButton()
        self.start_button.setObjectName("start")
        for button in (self.open_button, self.cancel_button, self.start_button):
            row.addWidget(button)
        column.addLayout(row)
        return footer

    def _connect(self) -> None:
        self.add_files_button.clicked.connect(self.choose_files)
        self.drop.clicked.connect(self.choose_files)
        self.drop.dropped.connect(self.add_paths)
        self.add_folder_button.clicked.connect(self.choose_folder)
        self.remove_button.clicked.connect(self.remove_selected)
        self.clear_button.clicked.connect(self.clear_queue)
        self.start_button.clicked.connect(self.start)
        self.cancel_button.clicked.connect(self.ask_cancel)
        self.open_button.clicked.connect(self.open_output_folder)
        self.settings_button.clicked.connect(self.open_settings)
        self.check_button.clicked.connect(self.updates.open_and_check)
        self.update_button.clicked.connect(self.updates.update_all)
        self.language_box.currentIndexChanged.connect(self._interface_language_chosen)
        self.table.customContextMenuRequested.connect(self._queue_menu)
        self.table.doubleClicked.connect(lambda index: self.open_result(self.model.entries[index.row()]))
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.refresh())
        self.model.rowsInserted.connect(lambda *_: self.refresh())
        self.model.rowsRemoved.connect(lambda *_: self.refresh())
        self.runner.progress.connect(self.refresh)
        self.runner.said.connect(self.say)
        self.runner.finished.connect(self._batch_finished)
        self.updates.changed.connect(self.refresh)

        for button in (self.smart_button, self.beside_button):
            button.toggled.connect(self._options_changed)
        for box in (*self.format_boxes.values(), self.rotate_box, self.straighten_box, self.strong_box):
            box.toggled.connect(self._options_changed)
        self.document_language.currentIndexChanged.connect(self._options_changed)
        self.folder_edit.editingFinished.connect(self._options_changed)
        self.folder_choose.clicked.connect(self.choose_output)

        for keys, action in (
            ("Ctrl+O", self.choose_files),
            ("Ctrl+Shift+O", self.choose_folder),
            ("Ctrl+Return", self.start),
            ("F5", self.start),
        ):
            QShortcut(QKeySequence(keys), self, activated=action)
        delete = QAction(self.table)
        delete.setShortcut(QKeySequence(Qt.Key.Key_Delete))
        delete.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        delete.triggered.connect(self.remove_selected)
        self.table.addAction(delete)

    # -- texts -------------------------------------------------------------

    def retranslate(self) -> None:
        t = self.translate
        for button, key in (
            (self.add_files_button, "add_files"),
            (self.add_folder_button, "add_folder"),
            (self.start_button, "start"),
            (self.cancel_button, "cancel"),
            (self.open_button, "open_output"),
            (self.folder_choose, "change"),
        ):
            text = t(f"action.{key}")
            button.setText(text if button.icon().isNull() else f" {text}")
        self.drop.set_texts(t("drop.title"), t("drop.hint"), t("drop.more"))
        self.language_title.setText(t("option.language"))
        self.mode_title.setText(t("option.mode"))
        self.format_title.setText(t("option.formats"))
        self.output_title.setText(t("option.output"))
        self.cleanup_title.setText(t("option.cleanup"))
        self.activity_label.setText(t("log.title"))
        self.smart_button.setText(t("option.smart"))
        self.smart_hint.setText(t("option.smart.hint"))
        self.force_button.setText(t("option.force"))
        self.force_hint.setText(t("option.force.hint"))
        self.force_warning.setText(t("option.force.warning"))
        self.beside_button.setText(t("option.output.beside"))
        self.folder_button.setText(t("option.output.folder"))
        self.rotate_box.setText(t("option.rotate"))
        self.straighten_box.setText(t("option.straighten"))
        self.strong_box.setText(t("option.strong"))
        for kind, box in self.format_boxes.items():
            box.setText(t(f"format.{kind}"))
        self.document_language.setAccessibleName(t("option.language"))
        self.language_box.setAccessibleName(t("settings.interface_language"))
        self.matra.setAccessibleName(t("footer.progress"))
        self._fill_document_languages()
        self.model.retranslate()
        self._show_messages_again()
        self._fit_buttons()
        self.refresh()

    def _fill_document_languages(self) -> None:
        """Bengali and English first, then any other installed model."""
        from app.ocr.tesseract import installed_languages

        t, box = self.translate, self.document_language
        choices = [(["ben", "eng"], t("option.language.ben_eng")), (["ben"], t("option.language.ben"))]
        choices.append((["eng"], t("option.language.eng")))
        choices += [([code], code) for code in installed_languages(self.places) if code not in ("ben", "eng", "osd")]
        box.blockSignals(True)
        box.clear()
        for codes, name in choices:
            box.addItem(name, "+".join(codes))
        box.setCurrentIndex(max(0, box.findData("+".join(self.settings.languages))))
        box.blockSignals(False)

    def _fit_buttons(self) -> None:
        """Show button texts only if they fit; the icons and tooltips remain."""
        t = self.translate
        waiting = self.updates.count
        update_all = t("action.update_all") + (f" ({t.number(waiting)})" if waiting else "")
        buttons = (
            (self.check_button, t("action.check_updates")),
            (self.update_button, update_all),
            (self.settings_button, t("action.settings")),
        )
        narrow = self.width() < _NARROW
        for button, text in buttons:
            keep = not narrow or button is not self.settings_button
            button.setText(f" {caption(text)}" if keep else "")
            button.setToolTip("" if keep else text)
            button.setAccessibleName(text)
        self.version_label.setVisible(self.width() >= 760)
        roomy = self.splitter.widget(0).width() >= 520
        for button, key in ((self.remove_button, "action.remove"), (self.clear_button, "action.clear")):
            text = t(key)
            button.setText(f" {text}" if roomy else "")
            button.setToolTip("" if roomy else text)
            button.setAccessibleName(text)

    # -- options -----------------------------------------------------------

    def _load_options(self) -> None:
        s = self.settings
        self.language_box.setCurrentIndex(self.language_box.findData(s.language))
        (self.force_button if s.mode == "force" else self.smart_button).setChecked(True)
        for kind, box in self.format_boxes.items():
            box.setChecked(kind in s.formats)
        (self.beside_button if s.save_beside else self.folder_button).setChecked(True)
        self.folder_edit.setText(s.output_dir)
        self.folder_edit.setCursorPosition(0)  # show the start of a long path
        self.rotate_box.setChecked(s.auto_rotate)
        self.straighten_box.setChecked(s.straighten)
        self.strong_box.setChecked(s.strong_cleaning)
        self.force_warning.setVisible(s.mode == "force")
        self._folder_enabled()

    def _options_changed(self, *_: object) -> None:
        s = self.settings
        s.languages = str(self.document_language.currentData() or "ben+eng").split("+")
        s.mode = "force" if self.force_button.isChecked() else "smart"
        s.formats = [kind for kind, box in self.format_boxes.items() if box.isChecked()]
        s.save_beside = self.beside_button.isChecked()
        s.output_dir = self.folder_edit.text().strip()
        s.auto_rotate = self.rotate_box.isChecked()
        s.straighten = self.straighten_box.isChecked()
        s.strong_cleaning = self.strong_box.isChecked()
        self.force_warning.setVisible(s.mode == "force")
        self._folder_enabled()
        self.store.save()

    def _folder_enabled(self) -> None:
        chosen = self.folder_button.isChecked()
        self.folder_edit.setEnabled(chosen)
        self.folder_choose.setEnabled(chosen)

    def _interface_language_chosen(self) -> None:
        self.set_interface_language(str(self.language_box.currentData()))

    def set_interface_language(self, code: str) -> None:
        if code != self.translate.language:
            self.settings.language = self.translate.language = code
            self.store.save()
            self.language_box.setCurrentIndex(self.language_box.findData(code))
            self.retranslate()

    # -- queue -------------------------------------------------------------

    def choose_files(self) -> None:
        patterns = " ".join(f"*{suffix}" for suffix in SUPPORTED_SUFFIXES)
        names, _ = QFileDialog.getOpenFileNames(
            self, self.translate("dialog.add_files"), "", f"{self.translate('dialog.filter')} ({patterns})"
        )
        if names:
            self.add_paths([Path(name) for name in names])

    def choose_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(self, self.translate("dialog.add_folder"))
        if name:
            self.add_paths([Path(name)])

    def add_paths(self, paths: list[Path]) -> None:
        found, skipped = find_files(paths)
        added = self.model.add(found)
        if added:
            self.say("log.added", {"count": len(added)})
            self.runner.count_pages(added)
        if skipped:
            self.say("log.skipped", {"count": skipped}, "warning")
        self._finish_text = ""
        self.refresh()

    def selected_rows(self) -> list[int]:
        return [index.row() for index in self.table.selectionModel().selectedRows()]

    def remove_selected(self) -> None:
        self.model.remove(self.selected_rows())

    def clear_queue(self) -> None:
        waiting = any(entry.state is not State.DONE for entry in self.model.entries)
        if self.model.entries and (not waiting or self._ask("ask.clear")):
            self.model.remove(range(len(self.model.entries)))
            self._finish_text = ""

    def _queue_menu(self, position: QPoint) -> None:
        rows = self.selected_rows()
        if not rows:
            return
        entries = [self.model.entries[row] for row in rows]
        menu, t = QMenu(self), self.translate
        if len(entries) == 1 and entries[0].outputs:
            for kind, path in entries[0].outputs.items():
                menu.addAction(f"{t('action.open_file')}: {t(f'format.{kind}')}", lambda p=path: self.open_path(Path(p)))
            menu.addAction(t("action.show_in_folder"), lambda: self.show_in_folder(entries[0]))
            menu.addSeparator()
        again = [entry for entry in entries if entry.state in (State.DONE, State.FAILED, State.CANCELLED)]
        if again:
            menu.addAction(t("action.read_again"), lambda: self.read_again(again))
        menu.addAction(t("action.remove"), self.remove_selected)
        menu.exec(self.table.viewport().mapToGlobal(position))

    def read_again(self, entries: list[Entry]) -> None:
        for entry in entries:
            entry.state, entry.message, entry.warnings, entry.done = State.WAITING, "", False, 0
            self.model.changed(entry)
        self._finish_text = ""
        self.refresh()

    # -- processing --------------------------------------------------------

    def start(self) -> None:
        if self.runner.running or self.updates.busy:
            return
        self._options_changed()
        problem = None
        if not self.model.entries:
            problem = "need.files"
        elif not self.settings.formats:
            problem = "need.format"
        elif not self.settings.save_beside and not self.settings.output_dir:
            problem = "need.folder"
        if problem:
            self.banner.show_message(self.translate(problem), "warning")
            return
        self.banner.hide()
        if self.model.count(State.WAITING) == 0:
            unfinished = [entry for entry in self.model.entries if entry.state in (State.FAILED, State.CANCELLED)]
            if not unfinished and not self._ask("ask.again"):
                return
            self.read_again(unfinished or self.model.entries)
        self._finish_text = ""
        self.runner.start(self.settings.ocr_options())
        self.refresh()
        self.cancel_button.setFocus()  # START OCR is off now, and the focus would land on another button

    def ask_cancel(self) -> None:
        if self.runner.running and self._ask("ask.cancel"):
            self.runner.cancel()

    def _batch_finished(self, completed: bool) -> None:
        counts = self.runner.counts()
        if completed:
            key = "footer.finished_errors" if counts["errors"] else "footer.finished"
            self._finish_text = self.translate(key, done=counts["done"], errors=counts["errors"])
            if self.settings.notify:
                self._notify(self._finish_text)
            if self.settings.open_when_done and counts["done"]:
                self.open_output_folder()
        else:
            self._finish_text = self.translate("footer.cancelled", done=counts["done"])
            self.say("log.cancelled", {}, "warning")
        self.refresh()
        self.updates.ocr_finished()

    def _notify(self, text: str) -> None:
        """Windows notification, plus a flashing taskbar button if another window is in front."""
        QApplication.alert(self, 4000)
        if QSystemTrayIcon.isSystemTrayAvailable():
            if self._tray is None:
                self._tray = QSystemTrayIcon(app_icon(), self)
                self._tray.setToolTip(APP_NAME)
                self._tray.messageClicked.connect(self._come_forward)
                self._tray.activated.connect(lambda *_: self._come_forward())
            self._tray.show()
            self._tray.showMessage(self.translate("toast.finished"), text, app_icon(), 8000)
            QTimer.singleShot(15_000, self._tray.hide)

    def _come_forward(self) -> None:
        self.showNormal() if self.isMinimized() else self.show()
        self.raise_()
        self.activateWindow()

    # -- results -----------------------------------------------------------

    def open_output_folder(self) -> None:
        selected = self.selected_rows()
        chosen = self.model.entries[selected[0]] if len(selected) == 1 else None
        if chosen is not None and chosen.outputs:
            folder = Path(next(iter(chosen.outputs.values()))).parent
        elif self.runner.last_output is not None:
            folder = self.runner.last_output.parent
        else:
            folder = Path(self.settings.output_dir)
            folder.mkdir(parents=True, exist_ok=True)
        self.open_path(folder)

    def open_result(self, entry: Entry) -> None:
        path = next(iter(entry.outputs.values()), None)
        self.open_path(Path(path) if path else entry.path)

    def show_in_folder(self, entry: Entry) -> None:
        path = Path(next(iter(entry.outputs.values())))
        if sys.platform == "win32" and path.exists():
            subprocess.Popen(f'explorer /select,"{path}"')
        else:
            self.open_path(path.parent)

    def open_path(self, path: Path) -> None:
        if path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            self.banner.show_message(self.translate("error.file_missing"), "warning")

    def choose_output(self) -> None:
        name = QFileDialog.getExistingDirectory(self, self.translate("dialog.output"), self.settings.output_dir)
        if name:
            self.folder_edit.setText(str(Path(name)))
            self.folder_edit.setCursorPosition(0)
            self._options_changed()

    # -- activity log ------------------------------------------------------

    def say(self, key: str, params: dict[str, Any], level: str = "info") -> None:
        self._messages.append((datetime.now(), key, params, level))
        del self._messages[:-3000]
        self._show_message(*self._messages[-1])

    def _show_message(self, when: datetime, key: str, params: dict[str, Any], level: str) -> None:
        t = self.translate
        values = dict(params)
        if "seconds" in values:
            seconds = values.pop("seconds")
            minutes = seconds >= 90
            amount = f"{seconds / 60:.1f}" if minutes else f"{seconds:.0f}"
            values["time"] = t("time.minutes" if minutes else "time.seconds", value=amount)
        text = t(key, **values)
        if key.startswith(("notice.", "error.")):
            text = t("log.failed", name=values.get("name", ""), message=text)
        line = f"{t.number(when.strftime('%H:%M:%S'))}  {text}"
        style = QTextCharFormat()
        style.setForeground(QColor(_LEVEL_COLOURS.get(level, theme.INK)))
        cursor = self.activity.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        if not self.activity.document().isEmpty():
            cursor.insertBlock()
        cursor.insertText(line, style)
        bar = self.activity.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _show_messages_again(self) -> None:
        self.activity.clear()
        for message in self._messages[-300:]:
            self._show_message(*message)

    # -- state -------------------------------------------------------------

    def refresh(self) -> None:
        """Make buttons and texts match what is going on."""
        t, runner = self.translate, self.runner
        entries, waiting = self.model.entries, self.model.count(State.WAITING)
        running, updating = runner.running, self.updates.busy
        self.drop.set_compact(bool(entries))
        self.lower.setVisible(bool(entries) or bool(self._messages))
        self.table.setVisible(bool(entries))
        self.options_widget.setEnabled(not running)
        self.start_button.setEnabled(not running and not updating)
        self.cancel_button.setEnabled(running and not runner.cancelling)
        self.remove_button.setEnabled(bool(self.selected_rows()))
        self.clear_button.setEnabled(bool(entries) and not running)
        self.check_button.setEnabled(not updating)
        self.update_button.setEnabled(not updating)
        self.update_button.setProperty("role", "attention" if self.updates.count else "")
        self.update_button.style().unpolish(self.update_button)
        self.update_button.style().polish(self.update_button)
        self._fit_buttons()

        self.matra.set_share(runner.share() if running else 1.0 if self._finish_text and runner.batch else 0.0)
        counts = ""
        if running:
            counts = t("footer.counts", **runner.counts())
            state = self._current_step()
        elif self._finish_text:
            state = self._finish_text
        elif waiting:
            state = t("footer.waiting", count=waiting)
        else:
            state = t("footer.ready")
        self._set_elided(self.state_label, state)
        self.count_label.setText(counts)
        self.count_label.setVisible(bool(counts))

    def _current_step(self) -> str:
        t, entry = self.translate, self.runner.current
        if self.runner.cancelling:
            return t("footer.stopping")
        if entry is None:
            return t("footer.starting")
        name = entry.path.name
        if entry.state is State.SAVING:
            return t("footer.saving", name=name)
        if entry.state is State.READING:
            if self.runner.page:
                return t("footer.page", name=name, page=self.runner.page, total=entry.pages or entry.total)
            return t("footer.reading", name=name)
        return t("footer.checking", name=name)

    def _set_elided(self, label: QLabel, text: str) -> None:
        room = max(60, label.width())
        label.setText(label.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, room))
        label.setToolTip(text)

    # -- settings and window -----------------------------------------------

    def open_settings(self, tab: str = "general") -> None:
        from app.gui.settings_dialog import SettingsDialog

        dialog = SettingsDialog(self, tab if isinstance(tab, str) else "general")
        dialog.exec()
        self._load_options()
        self.retranslate()

    def _ask(self, key: str, **params: Any) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(APP_NAME)
        box.setText(self.translate(key, **params))
        yes = box.addButton(self.translate("action.yes"), QMessageBox.ButtonRole.AcceptRole)
        no = box.addButton(self.translate("action.no"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no)
        box.exec()
        return box.clickedButton() is yes

    def _place_window(self) -> None:
        """Open at a comfortable size that never exceeds the screen."""
        saved = self.settings.window
        if saved and self.restoreGeometry(QByteArray.fromBase64(saved.encode("ascii"))):
            self._keep_on_screen()
            return
        area = self.screen().availableGeometry()
        self.resize(min(1160, area.width() - 20), min(760, area.height() - 48))
        frame = self.frameGeometry()
        frame.moveCenter(area.center())
        self.move(frame.topLeft())

    def _keep_on_screen(self) -> None:
        area = self.screen().availableGeometry()
        if self.isMaximized() or self.isFullScreen():
            return
        height = min(self.height(), area.height() - 36)
        self.resize(min(self.width(), area.width()), max(self.minimumHeight(), height))
        x = min(max(self.x(), area.left()), area.right() - self.width() + 1)
        y = min(max(self.y(), area.top()), max(area.top(), area.bottom() - self.height() - 30))
        self.move(x, y)

    def resizeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        super().resizeEvent(event)
        if hasattr(self, "state_label"):
            QTimer.singleShot(0, self.refresh)

    def dragEnterEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.add_paths(paths)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.runner.running and not self._ask("ask.quit"):
            event.ignore()
            return
        if not self.updates.may_close():
            event.ignore()
            return
        self.settings.window = bytes(self.saveGeometry().toBase64().data()).decode("ascii")
        self.store.save()
        if self.runner.running:
            self.runner.cancel()
        self.runner.stop_processes()
        event.accept()

    def select_row(self, row: int) -> None:
        self.table.selectionModel().select(
            self.model.index(row, 0),
            QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows,
        )
