"""Runs the queue: one document after another in the OCR process."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from app.core.history import History
from app.core.jobs import DocumentResult, OcrOptions
from app.gui.queue import ACTIVE, Entry, QueueModel, State
from app.paths import Layout
from app.workers.client import OcrClient

log = logging.getLogger("app.gui")


def keep_awake(active: bool) -> None:
    """Stop Windows from going to sleep in the middle of a long job."""
    if sys.platform == "win32":
        import ctypes

        continuous, system = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(continuous | (system if active else 0))


class QueueRunner(QObject):
    """Feeds the queue to the OCR process and reports what happens.

    ``said`` carries a message key, its parameters and a level for the
    activity log. ``finished`` is True when the queue ran to its end and False
    when the user cancelled it.
    """

    progress = Signal()
    said = Signal(str, dict, str)
    finished = Signal(bool)

    def __init__(self, layout: Layout, model: QueueModel, history: History) -> None:
        super().__init__()
        self.model = model
        self.history = history
        self.ocr = OcrClient(layout, self)
        self.ocr.event.connect(self._on_event)
        self.ocr.ended.connect(self._on_ended)
        self.counter = OcrClient(layout, self)  # counts pages of new files while OCR is busy
        self.counter.event.connect(self._on_count)
        self.current: Entry | None = None
        self.page = 0
        self.running = False
        self.cancelling = False
        self.batch: list[Entry] = []
        self.last_output: Path | None = None
        self._options = OcrOptions()

    # -- commands ----------------------------------------------------------

    def count_pages(self, entries: list[Entry]) -> None:
        for entry in entries:
            self.counter.send(cmd="probe", path=str(entry.path))

    def start(self, options: OcrOptions) -> None:
        self._options = options
        self.batch = [entry for entry in self.model.entries if entry.state is State.WAITING]
        self.running, self.cancelling = bool(self.batch), False
        if self.running:
            keep_awake(True)
            self._next()

    def cancel(self) -> None:
        if self.running and not self.cancelling:
            self.cancelling = True
            self.progress.emit()
            self.ocr.cancel()

    def stop_processes(self) -> None:
        """Close both processes so that component files can be replaced."""
        self.ocr.shutdown()
        self.counter.shutdown()

    # -- numbers for the window --------------------------------------------

    def share(self) -> float:
        """How much of the current batch is finished, from 0 to 1."""
        if not self.batch:
            return 0.0
        done = 0.0
        for entry in self.batch:
            if entry.finished:
                done += 1
            elif entry.state is State.SAVING:
                done += 0.95
            elif entry.state is State.READING and entry.total:
                done += 0.05 + 0.88 * entry.done / entry.total
        return done / len(self.batch)

    def counts(self) -> dict[str, int]:
        return {
            "done": sum(entry.state is State.DONE for entry in self.batch),
            "errors": sum(entry.state is State.FAILED for entry in self.batch),
            "left": sum(not entry.finished for entry in self.batch),
        }

    # -- the OCR process ---------------------------------------------------

    def _next(self) -> None:
        entry = next((e for e in self.batch if e.state is State.WAITING and e in self.model.entries), None)
        if entry is None or self.cancelling:
            self._end(completed=not self.cancelling)
            return
        self.current, self.page = entry, 0
        entry.state, entry.done, entry.total, entry.message, entry.warnings = State.CHECKING, 0, 0, "", False
        self.model.changed(entry)
        self.progress.emit()
        self.said.emit("log.started", {"name": entry.path.name}, "info")
        self.ocr.send(cmd="process", id=entry.id, path=str(entry.path), options=self._options.to_dict())

    def _on_event(self, message: dict[str, Any]) -> None:
        entry = self.current
        if entry is None or message.get("id") != entry.id:
            return
        kind, name = message["event"], entry.path.name
        if kind == "plan":
            entry.pages, entry.total = message["pages"], message["to_read"]
            said = {"name": name, "pages": entry.pages, "read": message["to_read"], "kept": message["kept"]}
            self.said.emit("log.plan", said, "info")
        elif kind == "stage":
            states = {"checking": State.CHECKING, "reading": State.READING, "saving": State.SAVING}
            entry.state = states[message["stage"]]
        elif kind == "page":
            entry.done = message["done"]
            self.page = message["page"]
            if message["state"] == "finished":
                self.said.emit("log.page", {"name": name, "page": message["page"]}, "detail")
        elif kind == "notice":
            entry.warnings = entry.warnings or message["level"] == "warning"
            self.said.emit(message["code"], {"name": name, **message["params"]}, message["level"])
        elif kind == "finished":
            self._document_done(entry, DocumentResult.from_dict(message["result"]))
            return
        elif kind == "failed":
            log.error("%s failed: %s %s", entry.path, message["code"], message.get("detail", ""))
            self._document_failed(entry, message["code"], message.get("params") or {})
            return
        self.model.changed(entry)
        self.progress.emit()

    def _document_done(self, entry: Entry, result: DocumentResult) -> None:
        entry.state, entry.outputs = State.DONE, result.outputs
        entry.done = entry.total
        first = next(iter(result.outputs.values()), None)
        self.last_output = Path(first) if first else self.last_output
        self.history.add(result)
        files = ", ".join(Path(path).name for path in result.outputs.values())
        self.said.emit("log.saved", {"name": entry.path.name, "files": files}, "good")
        self.said.emit("log.finished", {"name": entry.path.name, "seconds": result.seconds}, "good")
        self.model.changed(entry)
        self.current = None
        self._next()

    def _document_failed(self, entry: Entry, code: str, params: dict[str, Any]) -> None:
        entry.state = State.FAILED
        entry.message = self.model.translate(code, **params)
        self.said.emit(code, {"name": entry.path.name, "failed": True, **params}, "error")
        self.model.changed(entry)
        self.current = None
        self._next()

    def _on_ended(self, asked: bool) -> None:
        if not self.running:
            return
        entry = self.current
        if self.cancelling or asked:
            if entry is not None and entry.state in ACTIVE:
                entry.state = State.CANCELLED
                self.model.changed(entry)
            self._end(completed=False)
        elif entry is not None:  # a crash; the next document gets a new process
            self._document_failed(entry, "error.crashed" if entry.total or entry.pages else "error.start", {})

    def _end(self, *, completed: bool) -> None:
        self.running = self.cancelling = False
        self.current = None
        keep_awake(False)
        self.progress.emit()
        self.finished.emit(completed)

    # -- page counts -------------------------------------------------------

    def _on_count(self, message: dict[str, Any]) -> None:
        for entry in self.model.by_path(message.get("path", "")):
            if message["event"] == "probed":
                entry.pages = message["pages"]
            elif message["event"] == "probe_failed" and entry.state is State.WAITING:
                entry.message = self.model.translate(message["code"], **(message.get("params") or {}))
                entry.state = State.FAILED
                self.said.emit(message["code"], {"name": entry.path.name, "failed": True}, "error")
            self.model.changed(entry)
        self.progress.emit()
