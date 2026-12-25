"""Tools & Settings: preferences, updates, diagnostics, history and licences."""

from __future__ import annotations

import json
import logging
import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.gui import theme
from app.gui.icons import app_icon, icon
from app.gui.tasks import Task
from app.gui.widgets import Banner, caption, hint, section
from app.i18n import LANGUAGES
from app.paths import IS_WINDOWS, worker_command
from app.updates.service import clean_environment
from app.version import APP_NAME, APP_VERSION

if TYPE_CHECKING:
    from app.gui.main_window import MainWindow

log = logging.getLogger("app.gui")

_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0
_WORD_FONTS = (
    "Nirmala UI", "Noto Sans Bengali", "SolaimanLipi", "Kalpurush", "Nikosh", "SutonnyOMJ", "Vrinda", "Shonar Bangla",
)  # fmt: skip


def run_worker(window: MainWindow, *arguments: str, timeout: int = 900) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [*worker_command(window.places), *arguments],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
        creationflags=_NO_WINDOW,
        env=clean_environment(),
        check=False,
    )


def _table(columns: int) -> QTableWidget:
    table = QTableWidget(0, columns)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(32)
    table.setShowGrid(False)
    table.setWordWrap(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.horizontalHeader().setHighlightSections(False)
    return table


class SettingsDialog(QDialog):
    TABS = ("general", "results", "updates", "diagnostics", "history", "about")

    def __init__(self, window: MainWindow, tab: str = "general") -> None:
        super().__init__(window)
        self.window_ = window
        self.settings = window.settings
        self.report_file: Path | None = None
        self._tasks = 0
        self.setWindowIcon(app_icon())
        area = window.screen().availableGeometry()
        self.resize(min(780, area.width() - 30), min(620, area.height() - 60))
        self.setMinimumSize(520, 300)
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 8, 12, 12)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        column.addWidget(self.tabs, 1)
        self.close_button = QPushButton()
        self.close_button.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.close_button)
        column.addLayout(row)
        self._fill()
        self.tabs.setCurrentIndex(self.TABS.index(tab) if tab in self.TABS else 0)
        self.tabs.currentChanged.connect(self._tab_opened)
        self._tab_opened(self.tabs.currentIndex())

    @property
    def t(self) -> Any:
        return self.window_.translate

    def _fill(self) -> None:
        """Build every tab in the current language."""
        t, current = self.t, max(0, self.tabs.currentIndex())
        self.tabs.blockSignals(True)
        self.tabs.clear()
        for name in self.TABS:
            page = getattr(self, f"_page_{name}")()
            if name in ("diagnostics", "history"):
                self.tabs.addTab(page, caption(t(f"settings.tab.{name}")))
                continue
            scroll = QScrollArea()
            scroll.setWidget(page)
            scroll.setWidgetResizable(True)
            self.tabs.addTab(scroll, caption(t(f"settings.tab.{name}")))
        self.tabs.setCurrentIndex(current)
        self.tabs.blockSignals(False)
        self.setWindowTitle(f"{APP_NAME}: {t('settings.title')}")
        self.close_button.setText(t("action.close"))

    def _save(self, name: str, value: Any) -> None:
        setattr(self.settings, name, value)
        self.window_.store.save()

    def _check_box(self, key: str, name: str) -> QCheckBox:
        box = QCheckBox(self.t(key))
        box.setChecked(getattr(self.settings, name))
        box.toggled.connect(lambda on: self._save(name, on))
        return box

    @staticmethod
    def _page() -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(8, 14, 8, 8)
        column.setSpacing(8)
        return page, column

    # -- general and results -----------------------------------------------

    def _page_general(self) -> QWidget:
        t, (page, column) = self.t, self._page()
        form = QFormLayout()
        form.setHorizontalSpacing(18)
        language = QComboBox()
        for code, name in LANGUAGES.items():
            language.addItem(name, code)
        language.setCurrentIndex(language.findData(self.settings.language))
        language.currentIndexChanged.connect(lambda: self._change_language(language.currentData()))
        form.addRow(t("settings.interface_language"), language)
        parallel = QSpinBox()
        parallel.setRange(0, max(1, os.cpu_count() or 1))
        parallel.setSpecialValueText(t("settings.parallel.auto"))
        parallel.setValue(self.settings.parallel_pages)
        parallel.valueChanged.connect(lambda value: self._save("parallel_pages", value))
        form.addRow(t("settings.parallel"), parallel)
        form.addRow("", hint(t("settings.parallel.hint")))
        column.addLayout(form)
        column.addWidget(self._check_box("settings.read_twice", "read_twice"))
        column.addWidget(hint(t("settings.read_twice.hint")))
        column.addWidget(self._check_box("settings.enhance", "even_lighting"))
        column.addWidget(hint(t("settings.enhance.hint")))
        column.addSpacing(6)
        column.addWidget(self._check_box("settings.notify", "notify"))
        column.addWidget(self._check_box("settings.open_when_done", "open_when_done"))
        column.addStretch(1)
        return page

    def _change_language(self, code: str) -> None:
        self.window_.set_interface_language(code)
        self._fill()

    def _page_results(self) -> QWidget:
        t, (page, column) = self.t, self._page()
        form = QFormLayout()
        form.setHorizontalSpacing(18)
        font = QComboBox()
        font.setEditable(True)
        font.addItems(_WORD_FONTS)
        font.setCurrentText(self.settings.docx_font)
        font.currentTextChanged.connect(lambda name: name.strip() and self._save("docx_font", name.strip()))
        size = QDoubleSpinBox()
        size.setRange(8, 24)
        size.setSingleStep(0.5)
        size.setDecimals(1)
        size.setValue(self.settings.docx_size)
        size.valueChanged.connect(lambda value: self._save("docx_size", float(value)))
        form.addRow(t("settings.docx_font"), font)
        form.addRow(t("settings.docx_size"), size)
        column.addLayout(form)
        column.addSpacing(6)
        for key, name in (("page_markers", "page_markers"), ("join_lines", "join_lines"), ("bom", "txt_bom")):
            column.addWidget(self._check_box(f"settings.{key}", name))
        column.addStretch(1)
        return page

    # -- updates -----------------------------------------------------------

    def _page_updates(self) -> QWidget:
        t, (page, column) = self.t, self._page()
        updates = self.window_.updates
        buttons = QHBoxLayout()
        check = QPushButton(icon("update"), t("action.check_updates"))
        check.clicked.connect(updates.open_and_check)
        update_all = QPushButton(icon("update_all", theme.PAPER), t("action.update_all"))
        update_all.setProperty("role", "primary")
        update_all.clicked.connect(updates.update_all)
        buttons.addWidget(check)
        buttons.addWidget(update_all)
        buttons.addStretch(1)
        column.addLayout(buttons)
        last = self.settings.last_check
        when = t.number(datetime.fromisoformat(last).strftime("%d-%m-%Y %H:%M")) if last else t("settings.never")
        column.addWidget(hint(t("settings.last_check", when=when)))
        column.addSpacing(8)
        column.addWidget(self._check_box("settings.auto_check", "auto_check"))
        column.addWidget(hint(t("settings.auto_check.hint")))
        form = QFormLayout()
        form.setHorizontalSpacing(18)
        channel = QComboBox()
        for name in ("stable", "beta"):
            channel.addItem(t(f"settings.channel.{name}"), name)
        channel.setCurrentIndex(channel.findData(self.settings.channel))
        channel.currentIndexChanged.connect(lambda: self._change_channel(channel.currentData()))
        form.addRow(t("settings.channel"), channel)
        address = QLineEdit(self.settings.manifest_url)
        address.setPlaceholderText(self.window_.config.update_manifest_url or "https://")
        address.editingFinished.connect(lambda: self._save("manifest_url", address.text().strip()))
        form.addRow(t("settings.manifest_url"), address)
        form.addRow("", hint(t("settings.manifest_url.hint")))
        column.addLayout(form)
        column.addSpacing(8)
        saved = updates.service().previous_version()
        restore = QPushButton(t("settings.restore"))
        restore.setEnabled(saved is not None and not self.window_.runner.running and not updates.busy)
        restore.clicked.connect(self._restore)
        self.restore_changes = self._describe_backup(saved) if saved else ""
        text = t("settings.restore.hint", changes=self.restore_changes) if saved else t("settings.restore.none")
        row = QHBoxLayout()
        row.addWidget(restore)
        row.addStretch(1)
        column.addLayout(row)
        column.addWidget(hint(text))
        column.addStretch(1)
        return page

    def _change_channel(self, channel: str) -> None:
        self._save("channel", channel)
        self.window_.updates.result = None  # the old answer was for the other channel
        self.window_.updates.changed.emit()

    def _describe_backup(self, saved: dict[str, Any]) -> str:
        installed = {status.id: status.installed for status in self.window_.updates.statuses()}
        parts = []
        for name, item in saved["components"].items():
            before = (item["entry"] or {}).get("display_version") or (item["entry"] or {}).get("version") or "-"
            parts.append(f"{self.window_.updates.name(name)} {installed.get(name, '')} → {before}")
        return ", ".join(parts)

    def _restore(self) -> None:
        if self.window_._ask("update.restore.ask", changes=self.restore_changes):
            self.accept()
            self.window_.updates.open()
            self.window_.updates.restore_previous()

    # -- diagnostics -------------------------------------------------------

    def _page_diagnostics(self) -> QWidget:
        t, (page, column) = self.t, self._page()
        self.diag_banner = Banner()
        column.addWidget(self.diag_banner)
        self.diag_table = _table(3)
        self.diag_table.setHorizontalHeaderLabels([t("diag.component"), t("update.installed"), t("diag.state")])
        header = self.diag_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        column.addWidget(self.diag_table, 3)
        column.addWidget(section(t("diag.paths")))
        self.path_table = _table(2)
        self.path_table.horizontalHeader().hide()
        self.path_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.path_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        column.addWidget(self.path_table, 2)
        row = QHBoxLayout()
        self.refresh_button = QPushButton(icon("update"), t("diag.refresh"))
        self.refresh_button.clicked.connect(self.check_health)
        self.test_button = QPushButton(t("diag.selftest"))
        self.test_button.clicked.connect(self.self_test)
        self.report_button = QPushButton(t("diag.open_report"))
        self.report_button.clicked.connect(lambda: self._open(self.report_file))
        self.report_button.setVisible(self.report_file is not None)
        self.export_button = QPushButton(t("diag.export"))
        self.export_button.clicked.connect(self.export_log)
        for button in (self.refresh_button, self.test_button, self.report_button):
            row.addWidget(button)
        row.addStretch(1)
        row.addWidget(self.export_button)
        column.addLayout(row)
        self.health: dict[str, Any] | None = None
        return page

    def _tab_opened(self, index: int) -> None:
        name = self.TABS[index]
        if name == "diagnostics" and self.health is None and not self._tasks:
            self.check_health()
        elif name == "history":
            self._fill_history()

    def _busy(self, busy: bool) -> None:
        self._tasks += 1 if busy else -1
        for button in (self.refresh_button, self.test_button):
            button.setEnabled(not self._tasks)

    def check_health(self) -> None:
        self.diag_banner.show_message(self.t("diag.checking"), "info")
        self._busy(True)
        task = Task(lambda: json.loads(run_worker(self.window_, "health-check").stdout), self)
        task.succeeded.connect(self._show_health)
        task.failed.connect(self._health_failed)
        task.start()

    def _health_failed(self, exc: BaseException) -> None:
        log.error("The health check could not run: %s", exc)
        self._busy(False)
        self.diag_banner.show_message(self.t("error.start"), "error")

    def _show_health(self, report: dict[str, Any]) -> None:
        self._busy(False)
        self.health = report
        self.diag_banner.hide()
        t, checks = self.t, report["checks"]
        self.diag_table.setRowCount(0)
        packages = report["versions"].get("packages", {})
        for name, check in checks.items():
            row = self.diag_table.rowCount()
            self.diag_table.insertRow(row)
            detail = check["detail"] if name not in ("recognition",) else ""
            if name.startswith("language_") and check["ok"]:
                entry = next((s for s in self.window_.updates.statuses() if s.id == f"model-{name[9:]}"), None)
                detail = entry.installed if entry else ""
            state = QTableWidgetItem(t("diag.ok" if check["ok"] else "diag.problem"))
            state.setForeground(QColor(theme.LEAF if check["ok"] else theme.BRICK))
            state.setToolTip(check["detail"])
            for column, item in enumerate((QTableWidgetItem(t(f"check.{name}")), QTableWidgetItem(detail), state)):
                self.diag_table.setItem(row, column, item)
        names = {"ocrmypdf", "pypdfium2", "pymupdf"}
        for package, version in packages.items():
            if package not in names:
                row = self.diag_table.rowCount()
                self.diag_table.insertRow(row)
                for column, text in enumerate((package, version or "", "")):
                    self.diag_table.setItem(row, column, QTableWidgetItem(text))
        self.path_table.setRowCount(0)
        for name, path in report["paths"].items():
            row = self.path_table.rowCount()
            self.path_table.insertRow(row)
            item = QTableWidgetItem(path)
            item.setToolTip(path)
            self.path_table.setItem(row, 0, QTableWidgetItem(t(f"path.{name}")))
            self.path_table.setItem(row, 1, item)

    def self_test(self) -> None:
        if self.window_.runner.running or self.window_.updates.busy:
            self.diag_banner.show_message(self.t("diag.busy"), "warning")
            return
        folder = self.window_.places.data_dir / "self-test" / datetime.now().strftime("%Y%m%d-%H%M%S")
        self.diag_banner.show_message(self.t("diag.testing"), "info")
        self._busy(True)
        task = Task(lambda: run_worker(self.window_, "self-test", "--report", str(folder)).returncode, self)
        task.succeeded.connect(lambda code: self._tested(code, folder))
        task.failed.connect(self._health_failed)
        task.start()

    def _tested(self, code: int, folder: Path) -> None:
        self._busy(False)
        self.report_file = folder / "report.html"
        self.report_button.setVisible(self.report_file.exists())
        self.diag_banner.show_message(self.t("diag.passed" if code == 0 else "diag.failed"), "good" if code == 0 else "error")

    def export_log(self) -> None:
        from app.diagnostics.export import export_diagnostics

        name = f"BanglaOCRStudio-diagnostics-{datetime.now():%Y%m%d-%H%M}.zip"
        target, _ = QFileDialog.getSaveFileName(self, self.t("diag.export"), str(Path.home() / name), "ZIP (*.zip)")
        if not target:
            return
        try:
            export_diagnostics(self.window_.places, Path(target), self.health)
            self.diag_banner.show_message(self.t("diag.exported", path=target), "good")
        except OSError as exc:
            log.warning("The diagnostic log could not be saved: %s", exc)
            self.diag_banner.show_message(self.t("error.output"), "error")

    # -- history -----------------------------------------------------------

    def _page_history(self) -> QWidget:
        t, (page, column) = self.t, self._page()
        self.history_hint = hint(t("history.empty"))
        column.addWidget(self.history_hint)
        self.history_table = _table(3)
        self.history_table.setHorizontalHeaderLabels([t("history.when"), t("history.file"), t("history.result")])
        header = self.history_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.history_table.doubleClicked.connect(lambda index: self._open_history(index.row()))
        column.addWidget(self.history_table, 1)
        row = QHBoxLayout()
        self.history_open = QPushButton(icon("folder"), t("action.show_in_folder"))
        self.history_open.clicked.connect(lambda: self._open_history(self.history_table.currentRow()))
        self.history_clear = QPushButton(icon("clear"), t("history.clear"))
        self.history_clear.clicked.connect(self._clear_history)
        row.addWidget(self.history_open)
        row.addStretch(1)
        row.addWidget(self.history_clear)
        column.addLayout(row)
        return page

    def _fill_history(self) -> None:
        t = self.t
        self.history_entries = self.window_.history.entries()
        self.history_table.setRowCount(len(self.history_entries))
        for row, entry in enumerate(self.history_entries):
            when = t.number(str(entry["time"]).replace("T", "  "))
            texts = (when, Path(entry["source"]).name, t("history.pages", pages=entry["pages"]))
            for column, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setToolTip(entry["source"] if column == 1 else "")
                self.history_table.setItem(row, column, item)
        self.history_hint.setVisible(not self.history_entries)
        self.history_open.setEnabled(bool(self.history_entries))
        self.history_clear.setEnabled(bool(self.history_entries))

    def _open_history(self, row: int) -> None:
        if 0 <= row < len(self.history_entries):
            output = next(iter(self.history_entries[row]["outputs"].values()), None)
            self._open(Path(output).parent if output else None)

    def _clear_history(self) -> None:
        self.window_.history.clear()
        self._fill_history()

    # -- about -------------------------------------------------------------

    def _page_about(self) -> QWidget:
        t, (page, column) = self.t, self._page()
        title = QLabel(f"{APP_NAME} {APP_VERSION}")
        title.setObjectName("appName")
        column.addWidget(title)
        for key in ("about.text", "about.license"):
            text = QLabel(t(key))
            text.setWordWrap(True)
            column.addWidget(text)
        column.addSpacing(6)
        places = self.window_.places
        row = QHBoxLayout()
        manual = next(iter(sorted((places.app_dir / "docs").glob("*Manual*.pdf"))), None)
        for key, target in (
            ("about.manual", manual),
            ("about.notices", places.app_dir / "THIRD_PARTY_NOTICES.txt"),
            ("about.source", self.window_.config.source_code_url),
        ):
            button = QPushButton(t(key))
            button.setEnabled(bool(target) and (isinstance(target, str) or target.exists()))
            button.clicked.connect(lambda _=False, where=target: self._open(where))
            row.addWidget(button)
        row.addStretch(1)
        column.addLayout(row)
        column.addStretch(1)
        return page

    def _open(self, target: Path | str | None) -> None:
        if isinstance(target, Path) and target.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        elif isinstance(target, str) and target.startswith("https://"):
            QDesktopServices.openUrl(QUrl(target))
        elif target:
            QMessageBox.information(self, APP_NAME, self.t("error.file_missing"))

    def keyPressEvent(self, event: Any) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return  # finishing a text field must not close the dialog
        super().keyPressEvent(event)

    def done(self, result: int) -> None:
        for task in self.findChildren(Task):
            task.succeeded.disconnect()
            task.failed.disconnect()
            task.setParent(self.window_)
        super().done(result)
