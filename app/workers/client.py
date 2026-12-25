"""The window's connection to the OCR process."""

from __future__ import annotations

import json
import logging
from typing import Any

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from app.core.workspace import remove_work
from app.paths import Layout, worker_command

log = logging.getLogger("app.client")

_START_TIMEOUT = 60_000
_CANCEL_TIMEOUT = 8_000


class OcrClient(QObject):
    """Starts the OCR process when it is needed and restarts it after a crash."""

    event = Signal(dict)
    ended = Signal(bool)  # True if it ended because we asked

    def __init__(self, layout: Layout, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._layout = layout
        self._process: QProcess | None = None
        self._pid = 0
        self._buffer = b""
        self._waiting: list[bytes] = []
        self._ready = False
        self._stopping = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._kill)

    @property
    def running(self) -> bool:
        return self._process is not None

    def send(self, **request: Any) -> None:
        """Queue a request, starting the process first if necessary."""
        self._waiting.append(json.dumps(request, ensure_ascii=False).encode("utf-8") + b"\n")
        if self._process is None:
            self._start()
        elif self._ready:
            self._flush()

    def cancel(self) -> None:
        """Stop the current document. The process ends and starts again when needed."""
        self._waiting.clear()
        if self._process is None:
            return
        self._stopping = True
        if self._ready:
            self._process.write(b'{"cmd": "cancel"}\n')
            self._timer.start(_CANCEL_TIMEOUT)
        else:
            self._kill()

    def shutdown(self, wait_ms: int = 5000) -> None:
        """End the process and wait, so that its files can be replaced."""
        self._waiting.clear()
        process = self._process
        if process is None:
            return
        self._stopping = True
        process.closeWriteChannel()
        if not process.waitForFinished(wait_ms):
            process.kill()
            process.waitForFinished(3000)

    # -- internal ----------------------------------------------------------

    def _start(self) -> None:
        command = [*worker_command(self._layout), "serve"]
        process = QProcess(self)
        process.setProgram(command[0])
        process.setArguments(command[1:])
        process.setStandardErrorFile(QProcess.nullDevice())
        process.readyReadStandardOutput.connect(self._read)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._error)
        self._process, self._buffer = process, b""
        self._ready = self._stopping = False
        self._timer.start(_START_TIMEOUT)
        process.start()

    def _flush(self) -> None:
        if self._process is not None:
            for request in self._waiting:
                self._process.write(request)
            self._waiting.clear()

    def _read(self) -> None:
        if self._process is None:
            return
        self._buffer += bytes(self._process.readAllStandardOutput().data())
        *lines, self._buffer = self._buffer.split(b"\n")
        for line in lines:
            try:
                message = json.loads(line)
            except ValueError:
                log.warning("Unexpected output from the OCR process: %r", line[:200])
                continue
            if message.get("event") == "ready":
                self._ready = True
                self._pid = self._process.processId()
                self._timer.stop()
                self._flush()
            else:
                self.event.emit(message)

    def _error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            log.error("The OCR process could not be started: %s", self._process and self._process.errorString())
            self._waiting.clear()
            self._forget(asked=False)

    def _finished(self, code: int, status: QProcess.ExitStatus) -> None:
        self._read()
        if not self._stopping:
            log.error("The OCR process ended unexpectedly with code %s (%s)", code, status.name)
        self._forget(asked=self._stopping)

    def _forget(self, *, asked: bool) -> None:
        self._timer.stop()
        process, self._process = self._process, None
        self._ready = False
        if process is not None:
            pid, self._pid = self._pid, 0
            QTimer.singleShot(1000, lambda: remove_work(self._layout, pid))  # Tesseract may need a moment to end
            process.deleteLater()
            self.ended.emit(asked)

    def _kill(self) -> None:
        if self._process is not None:
            log.warning("The OCR process did not answer and is being stopped")
            self._process.kill()
