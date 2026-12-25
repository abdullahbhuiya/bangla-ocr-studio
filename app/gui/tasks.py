"""Run slow work without freezing the window."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal

log = logging.getLogger("app.gui")


class Task(QThread):
    """Calls ``work`` in a thread. Exactly one of the two signals follows."""

    succeeded = Signal(object)
    failed = Signal(object)

    def __init__(self, work: Callable[[], Any], parent: QObject) -> None:
        super().__init__(parent)
        self._work = work
        self.finished.connect(self.deleteLater)

    def run(self) -> None:
        try:
            result = self._work()
        except BaseException as exc:
            self.failed.emit(exc)
        else:
            self.succeeded.emit(result)
