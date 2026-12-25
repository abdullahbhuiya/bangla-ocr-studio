"""Update manager: what the buttons do, and the dialog that shows it."""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.gui import theme
from app.gui.icons import icon
from app.gui.tasks import Task
from app.gui.widgets import Banner, section
from app.paths import GUI_EXE, IS_FROZEN, UPDATER_EXE
from app.updates import errors
from app.updates.compat import UpdatePlan
from app.updates.components import GROUPS, component, display_order, is_known, model_language
from app.updates.service import CheckResult, ComponentStatus, State, UpdateService
from app.updates.transaction import Transaction, find_unfinished
from app.version import APP_NAME

if TYPE_CHECKING:
    from app.gui.main_window import MainWindow

log = logging.getLogger("app.updates")

_CHECK_EVERY = timedelta(hours=20)
_WORKING = (State.DOWNLOADING, State.VERIFYING, State.INSTALLING)


class UpdateController(QObject):
    """Holds the state of the update manager. The dialog only displays it."""

    changed = Signal()
    _step = Signal(str, object, float, float)  # float, because sizes can exceed a 32-bit integer

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window = window
        self.result: CheckResult | None = None
        self.message, self.message_kind = "", "info"
        self.live: dict[str, tuple[State, float, float]] = {}
        self.phase = ""  # "", checking, downloading or installing
        self._dialog: UpdateDialog | None = None
        self._service: UpdateService | None = None
        self._install_when_free = False
        self._step.connect(self._on_step)

    # -- facts -------------------------------------------------------------

    @property
    def t(self) -> Any:
        return self.window.translate

    @property
    def count(self) -> int:
        return self.result.count if self.result else 0

    @property
    def busy(self) -> bool:
        """True while files are being fetched or replaced, when OCR must not start."""
        return self.phase in ("downloading", "installing")

    def service(self) -> UpdateService:
        settings = self.window.settings
        url = settings.manifest_url or self.window.config.update_manifest_url
        return UpdateService(self.window.places, url, channel=settings.channel)

    def name(self, component_id: str) -> str:
        language = model_language(component_id)
        text = self.t(f"component.{component_id}")
        if text == f"component.{component_id}" and language:
            return self.t("component.model", language=language)
        return text

    def names(self, ids: list[str]) -> str:
        return ", ".join(self.name(i) for i in sorted(ids, key=display_order))

    def statuses(self) -> list[ComponentStatus]:
        if self.result:
            return self.result.components
        from app.updates import registry

        try:
            installed = registry.load(self.window.places.registry_file).components
        except errors.UpdateError:
            return []
        return [
            ComponentStatus(name, State.UNKNOWN, installed=item.shown_version, details=dict(item.details))
            for name, item in sorted(installed.items(), key=lambda pair: display_order(pair[0]))
        ]

    # -- starting up -------------------------------------------------------

    def at_startup(self) -> None:
        """Report on an update that ran while the program was closed, then look for new ones."""
        self._report_last_result()
        settings = self.window.settings
        if not settings.auto_check or not (settings.manifest_url or self.window.config.update_manifest_url):
            return
        try:
            recent = datetime.now() - datetime.fromisoformat(settings.last_check) < _CHECK_EVERY
        except ValueError:
            recent = False
        if not recent:
            QTimer.singleShot(4000, lambda: self.check(quiet=True))

    def _report_last_result(self) -> None:
        path = self.window.places.updates_dir / "last-result.json"
        try:
            result = json.loads(path.read_text(encoding="utf-8"))
            path.unlink()
        except (OSError, ValueError):
            return
        log.info("Last update: %s", result)
        if result.get("status") == "installed":
            names = self.names([name for name in result.get("components", []) if is_known(name)])
            text = self.t("update.restored") if result.get("kind") == "restore" else self.t("update.done", names=names)
            self.window.banner.show_message(text, "good")
        else:
            self.window.banner.show_message(self.t("update.undone"), "warning")

    # -- checking ----------------------------------------------------------

    def open(self) -> UpdateDialog:
        if self._dialog is None:
            self._dialog = UpdateDialog(self)
            self._dialog.finished.connect(self._dialog_closed)
        self._dialog.refresh()
        self._dialog.show()
        self._dialog.raise_()
        self._dialog.activateWindow()
        return self._dialog

    def _dialog_closed(self) -> None:
        if self._dialog is not None:
            self._dialog.deleteLater()
            self._dialog = None

    def open_and_check(self) -> None:
        self.open()
        self.check()

    def check(self, *, quiet: bool = False, then: Any = None) -> None:
        if self.phase:
            return
        self.phase = "checking"
        if not quiet:
            self._say(self.t("update.checking"), "info")
        service = self.service()
        task = Task(service.check, self)
        task.succeeded.connect(lambda result: self._checked(result, quiet, then))
        task.failed.connect(lambda exc: self._check_failed(exc, quiet))
        task.start()
        self.changed.emit()

    def _checked(self, result: CheckResult, quiet: bool, then: Any) -> None:
        self.phase, self.result, self.live = "", result, {}
        self.window.settings.last_check = datetime.now().isoformat(timespec="minutes")
        self.window.store.save()
        if result.count:
            size = self.size_text(result.plan.download_size)
            self._say(self.t("update.found", count=result.count, size=size), "info")
            if quiet:
                key = "update.after_ocr" if self.window.runner.running else "update.found"
                self.window.banner.show_message(self.t(key, count=result.count, size=size), "info")
        else:
            also = self.t("update.none.also")
            self._say("\n".join(filter(None, (self.t("update.none"), also))), "good")
        self.changed.emit()
        if then:
            then()

    def _check_failed(self, exc: BaseException, quiet: bool) -> None:
        self.phase = ""
        log.warning("Checking for updates failed: %s", exc)
        kind = "info" if isinstance(exc, errors.Offline | errors.NotConfigured) else "error"
        if not quiet:
            self._say(self.explain(exc), kind)
        self.changed.emit()

    def explain(self, exc: BaseException) -> str:
        if not isinstance(exc, errors.UpdateError):
            log.error("Unexpected update error", exc_info=exc)
            return self.t("update.error.unexpected")
        text = self.t(exc.code)
        also = self.t(f"{exc.code}.also")
        return f"{text}\n{also}" if also and also != f"{exc.code}.also" else text

    # -- installing --------------------------------------------------------

    def update_all(self) -> None:
        dialog = self.open()
        if self.result is None:
            self.check(then=lambda: self.count and self.update_all())
        elif self.count:
            self._confirm(self.result.plan, dialog)
        else:
            self.check()

    def update_components(self, wanted: list[str]) -> None:
        if self.result is None:
            self.check()
            return
        try:
            plan = self.service().plan_for(self.result.manifest, wanted)
        except errors.UpdateError as exc:
            self._say(self.explain(exc), "error")
            self.changed.emit()
            return
        if plan.releases:
            self._confirm(plan, self._dialog or self.window)

    def update_group(self, group: str) -> None:
        self.update_components(self.waiting_in(group))

    def waiting_in(self, group: str) -> list[str]:
        offered = self.result.components if self.result else []
        return [s.id for s in offered if s.state is State.AVAILABLE and component(s.id).group == group]

    def _confirm(self, plan: UpdatePlan, parent: Any) -> None:
        if self.window.runner.running:
            self._say(self.t("update.after_ocr"), "info")
            self._install_when_free = True
            self.changed.emit()
            return
        if self.phase:
            return
        t = self.t
        releases = sorted(plan.releases, key=lambda r: display_order(r.component))
        current = {status.id: status.installed for status in self.statuses()}
        lines = []
        for release in releases:
            before = current.get(release.component, "")
            change = f"{before} → {release.shown_version}" if before else release.shown_version
            lines.append(f"• {self.name(release.component)}: {change} ({self.size_text(release.size)})")
        text = ["\n".join(lines), t("update.confirm.size", size=self.size_text(plan.download_size))]
        if plan.along_with:
            text.append(t("update.confirm.along", names=self.names([r.component for r in releases])))
        if any(component(r.component).needs_restart for r in releases):
            text.append(t("update.restart_note"))
        text.append(t("update.confirm.safe"))
        box = QMessageBox(parent)
        box.setWindowTitle(APP_NAME)
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(t("update.confirm.title"))
        box.setInformativeText("\n\n".join(text))
        install = box.addButton(t("update.confirm.install"), QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(t("action.cancel_short"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() is install:
            self.install(plan)

    def install(self, plan: UpdatePlan) -> None:
        self.phase, self.live = "downloading", {}
        self.message = ""
        self._service = service = self.service()
        self._run(lambda: service.prepare(plan, self._notify), self._prepared)

    def restore_previous(self) -> None:
        service = self.service()
        self.phase, self.live = "installing", {}
        self._run(service.prepare_restore, self._prepared)

    def _run(self, work: Any, done: Any) -> None:
        task = Task(work, self)
        task.succeeded.connect(done)
        task.failed.connect(self._install_failed)
        task.start()
        self.changed.emit()

    def _notify(self, name: str, state: State, done: int, total: int) -> None:
        self._step.emit(name, state, float(done), float(total))  # called from the thread

    def _on_step(self, name: str, state: State, done: float, total: float) -> None:
        self.live[name] = (state, done, total)
        self.changed.emit()

    def _prepared(self, transaction: Transaction) -> None:
        service = self._service or self.service()
        self.phase = "installing"
        for item in transaction.data["components"]:
            self.live[item["id"]] = (State.INSTALLING, 0, 0)
        self.window.runner.stop_processes()  # lets go of every component file
        if service.needs_restart(transaction):
            for item in transaction.data["components"]:
                self.live[item["id"]] = (State.RESTART, 0, 0)
            self.changed.emit()
            self._hand_over(service, transaction)
            return
        self._run(lambda: service.install(transaction, self._notify) or transaction, self._installed)

    def _hand_over(self, service: UpdateService, transaction: Transaction) -> None:
        restart = [str(self.window.places.app_dir / GUI_EXE)] if IS_FROZEN else [sys.executable, "main.py"]
        self.window.store.save()
        try:
            service.hand_over(transaction, restart, self.window.translate.language)
        except (OSError, errors.UpdateError) as exc:
            self._install_failed(exc)
            return
        self.phase = ""
        QTimer.singleShot(300, QApplication.quit)

    def _installed(self, transaction: Transaction) -> None:
        self.phase, self._service = "", None
        self.live = {}
        restored = transaction.data.get("kind") == "restore"
        names = self.names([item["id"] for item in transaction.data["components"]])
        text = self.t("update.restored") if restored else self.t("update.done", names=names)
        self._say(text, "good")
        if self.result:
            try:
                from app.updates import registry

                installed = registry.load(self.window.places.registry_file)
                self.result = self.service().evaluate(self.result.manifest, installed)
            except errors.UpdateError:
                self.result = None
        self.window.retranslate()
        self.changed.emit()

    def _install_failed(self, exc: BaseException) -> None:
        self.phase, self._service = "", None
        if isinstance(exc, errors.UpdateCancelled):
            self.live = {}
            self._say(self.t("update.stopped"), "info")
        else:
            log.error("The update failed: %s", exc, exc_info=exc)
            for name, (state, _, _) in list(self.live.items()):
                if state in _WORKING or state is State.RESTART:
                    self.live[name] = (State.FAILED, 0, 0)
            self._say(self.explain(exc), "error")
        self.changed.emit()

    def stop_download(self) -> None:
        if self._service is not None and self.phase == "downloading":
            self._service.cancel()

    # -- cooperation with the window ---------------------------------------

    def ocr_finished(self) -> None:
        if self._install_when_free or self.count:
            self._install_when_free = False
            if self._dialog is not None:
                self._dialog.refresh()

    def may_close(self) -> bool:
        if self.phase == "installing":
            return False
        self.stop_download()
        for task in self.findChildren(Task):
            task.wait(8000)
        return True

    # -- texts -------------------------------------------------------------

    def _say(self, text: str, kind: str) -> None:
        self.message, self.message_kind = text, kind

    def size_text(self, size: float) -> str:
        if size >= 2**20:
            text = f"{size / 2**20:.1f} MB"
        else:
            text = f"{max(1, round(size / 1024))} KB"
        return self.t.number(text)


class UpdateDialog(QDialog):
    COLUMNS = ("component", "installed", "available", "status", "size", "released", "action")

    def __init__(self, controller: UpdateController) -> None:
        super().__init__(controller.window)
        self.controller = controller
        self.rows: list[ComponentStatus] = []
        self._buttons: dict[str, QPushButton] = {}
        self._details_shown = ""
        self.setWindowIcon(icon("update"))
        area = controller.window.screen().availableGeometry()
        self.resize(min(980, area.width() - 30), min(620, area.height() - 60))
        self.setMinimumSize(560, 320)

        column = QVBoxLayout(self)
        column.setContentsMargins(16, 14, 16, 14)
        column.setSpacing(10)
        self.banner = Banner()
        column.addWidget(self.banner)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.itemSelectionChanged.connect(self._show_details)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(76)
        header.resizeSection(0, 220)
        column.addWidget(self.table, 3)
        self.details_label = section()
        self.details = QTextBrowser()
        self.details.setOpenExternalLinks(True)
        self.details.setMinimumHeight(60)
        column.addWidget(self.details_label)
        column.addWidget(self.details, 1)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(8)
        self.progress.setTextVisible(False)
        self.progress.hide()
        column.addWidget(self.progress)

        self.groups = QGridLayout()
        self.groups.setSpacing(6)
        self.group_buttons = {}
        for name in GROUPS:
            button = QPushButton()
            button.clicked.connect(lambda _=False, g=name: controller.update_group(g))
            self.group_buttons[name] = button
        column.addLayout(self.groups)

        bottom = QHBoxLayout()
        self.check_button = QPushButton(icon("update"), "")
        self.check_button.clicked.connect(lambda: controller.check())
        self.stop_button = QPushButton(icon("cancel"), "")
        self.stop_button.clicked.connect(controller.stop_download)
        self.all_button = QPushButton()
        self.all_button.setProperty("role", "primary")
        self.all_button.clicked.connect(controller.update_all)
        self.close_button = QPushButton()
        self.close_button.clicked.connect(self.close)
        bottom.addWidget(self.check_button)
        bottom.addWidget(self.stop_button)
        bottom.addStretch(1)
        bottom.addWidget(self.all_button)
        bottom.addWidget(self.close_button)
        column.addLayout(bottom)
        controller.changed.connect(self.refresh)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self) -> None:
        """Use two rows of buttons, and leave out the details, on small screens."""
        buttons = list(self.group_buttons.values())
        needed = sum(button.sizeHint().width() for button in buttons) + 6 * len(buttons)
        columns = len(buttons) if needed <= self.width() - 32 else 3
        for index, button in enumerate(buttons):
            self.groups.addWidget(button, index // columns, index % columns)
        for widget in (self.details_label, self.details):
            widget.setVisible(self.height() >= 430)

    def refresh(self) -> None:
        c, t = self.controller, self.controller.t
        self.setWindowTitle(f"{APP_NAME}: {t('update.title')}")
        self.table.setHorizontalHeaderLabels([t(f"update.{name}") for name in self.COLUMNS])
        self.details_label.setText(t("update.changes"))
        for name, button in self.group_buttons.items():
            button.setText(t(f"update.group.{name}"))
            button.setEnabled(bool(c.waiting_in(name)) and not c.phase)
        self.check_button.setText(t("action.check_updates"))
        self.check_button.setEnabled(not c.phase)
        self.all_button.setText(t("action.update_all"))
        self.all_button.setEnabled(bool(c.count) and not c.phase)
        self.stop_button.setText(t("update.stop"))
        self.stop_button.setVisible(c.phase == "downloading")
        self.close_button.setText(t("action.close"))
        idle = f"update.phase.{c.phase}" if c.busy else "update.not_checked"
        self.banner.show_message(c.message or t(idle), c.message_kind if c.message else "info")
        self._fill_table()
        self._show_details()
        self._show_progress()
        self._arrange()

    def _fill_table(self) -> None:
        rows = self.controller.statuses()
        if [r.id for r in rows] != [r.id for r in self.rows]:
            self.table.setRowCount(0)
            self.table.setRowCount(len(rows))
            self._buttons.clear()
            for row, status in enumerate(rows):
                button = QPushButton()
                button.clicked.connect(lambda _=False, i=status.id: self.controller.update_components([i]))
                self._buttons[status.id] = button
                cell = QWidget()  # a table always shows its cell widgets, so the button needs a holder to hide in
                holder = QHBoxLayout(cell)
                holder.setContentsMargins(0, 0, 0, 0)  # the table already leaves the padding of an ordinary cell
                holder.addWidget(button)
                self.table.setCellWidget(row, 6, cell)
        self.rows = rows
        for row, status in enumerate(rows):
            for column, text in enumerate(self._texts(status)):
                item = self.table.item(row, column)
                if item is None:
                    item = QTableWidgetItem()
                    self.table.setItem(row, column, item)
                item.setText(text)
                item.setToolTip(text if column in (0, 3) else "")
            self._show_button(status)
        if rows:  # the table does not measure the buttons by itself
            width = max(button.sizeHint().width() for button in self._buttons.values()) + 2 * theme.CELL_PADDING + 4
            self.table.horizontalHeader().resizeSection(6, width)
        if rows and not self.table.selectedItems():
            waiting = next((i for i, s in enumerate(rows) if s.state is State.AVAILABLE), 0)
            self.table.selectRow(waiting)

    def _state(self, status: ComponentStatus) -> tuple[State, float, float]:
        return self.controller.live.get(status.id, (status.state, 0.0, 0.0))

    def _texts(self, status: ComponentStatus) -> tuple[str, ...]:
        c, t = self.controller, self.controller.t
        state, done, total = self._state(status)
        text = t(f"update.state.{state.value}")
        if state is State.DOWNLOADING and total:
            text += f" {t.number(f'{done / total:.0%}')}"
        release = status.release if status.state is not State.UP_TO_DATE else None
        return (
            c.name(status.id),
            status.installed,
            status.available,
            text,
            c.size_text(release.size) if release else "",
            t.number(release.released) if release else "",
        )

    def _show_button(self, status: ComponentStatus) -> None:
        c, t = self.controller, self.controller.t
        button = self._buttons[status.id]
        offered = status.state in (State.AVAILABLE, State.NOT_INSTALLED) and status.id not in c.live
        button.setText(t("update.row.install" if status.state is State.NOT_INSTALLED else "update.row.update"))
        button.setVisible(offered)
        button.setEnabled(not c.phase)

    def _show_details(self) -> None:
        c, t = self.controller, self.controller.t
        row = self.table.currentRow()
        if not 0 <= row < len(self.rows):
            self._details_shown = ""
            self.details.clear()
            return
        from html import escape

        status, parts = self.rows[row], []
        release = status.release if status.state is not State.UP_TO_DATE else None
        if release and release.note(t.language):
            parts.append(f"<p>{escape(release.note(t.language))}</p>")
        for conflict in status.conflicts:
            reason = t("update.blocked.reason", component=c.name(conflict.component), needs=c.name(conflict.needs),
                       rule=conflict.rule)  # fmt: skip
            parts.append(f"<p>{escape(reason)}</p>")
        if status.details:
            listing = ", ".join(f"{escape(k)} {escape(v)}" for k, v in status.details.items())
            parts.append(f"<p><b>{t('update.includes')}:</b> {listing}</p>")
        html = "".join(parts)
        if html != self._details_shown:  # setting it again would scroll back to the top
            self._details_shown = html
            self.details.setHtml(html)

    def _show_progress(self) -> None:
        c = self.controller
        self.progress.setVisible(c.busy)
        if not c.busy:
            return
        sizes = [(done, total) for state, done, total in c.live.values() if total]
        if c.phase == "installing" or not sizes:
            self.progress.setRange(0, 0)  # moving bar: the length is not known
            return
        self.progress.setRange(0, 1000)
        self.progress.setValue(round(1000 * sum(d for d, _ in sizes) / sum(t for _, t in sizes)))

    def keyPressEvent(self, event: Any) -> None:
        if event.key() == Qt.Key.Key_Escape and self.controller.busy:
            return
        super().keyPressEvent(event)


def recover_at_startup(window: MainWindow) -> bool:
    """Finish or undo an interrupted update. Returns False if the program must close."""
    service = window.updates.service()
    unfinished = find_unfinished(window.places.updates_dir)
    if not unfinished:
        return True
    lock = service.lock()
    if not lock.acquire():
        QMessageBox.information(window, APP_NAME, window.translate("update.running"))
        return False
    lock.release()
    if any(service.needs_restart(t) for t in unfinished) and IS_FROZEN:
        import subprocess

        from app.updates.service import clean_environment

        runner = window.places.updates_dir / "runner" / unfinished[0].id / UPDATER_EXE
        program = runner if runner.exists() else window.places.updater_dir / UPDATER_EXE
        journal = str(unfinished[0].journal)
        subprocess.Popen([str(program), "--transaction", journal, "--recover"], env=clean_environment())
        return False
    try:
        service.recover_interrupted()
        window.banner.show_message(window.translate("update.recovered"), "warning")
    except errors.UpdateError as exc:
        window.banner.show_message(window.updates.explain(exc), "error")
    return True
