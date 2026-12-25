"""The list of files to process."""

from __future__ import annotations

import itertools
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtGui import QBrush, QColor

from app.core.jobs import SUPPORTED_SUFFIXES, is_image
from app.gui import theme
from app.i18n import Translator

_Index = QModelIndex | QPersistentModelIndex
_numbers = itertools.count(1)


class State(Enum):
    WAITING = auto()
    CHECKING = auto()
    READING = auto()
    SAVING = auto()
    DONE = auto()
    FAILED = auto()
    CANCELLED = auto()


ACTIVE = (State.CHECKING, State.READING, State.SAVING)
_COLOURS = {State.DONE: theme.LEAF, State.FAILED: theme.BRICK, State.CANCELLED: theme.QUIET, State.WAITING: theme.QUIET}


@dataclass
class Entry:
    path: Path
    id: int = field(default_factory=lambda: next(_numbers))
    pages: int | None = None
    state: State = State.WAITING
    done: int = 0
    total: int = 0
    warnings: bool = False
    message: str = ""
    outputs: dict[str, str] = field(default_factory=dict)

    @property
    def finished(self) -> bool:
        return self.state in (State.DONE, State.FAILED)


def find_files(paths: Iterable[Path]) -> tuple[list[Path], int]:
    """Expand folders and drop unsupported files. Returns the files and how many were dropped."""
    found, skipped = [], 0
    for path in paths:
        if path.is_dir():
            inside = (p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES)
            found += sorted(inside, key=lambda p: str(p).lower())
        elif path.suffix.lower() in SUPPORTED_SUFFIXES:
            found.append(path)
        else:
            skipped += 1
    return found, skipped


class QueueModel(QAbstractTableModel):
    COLUMNS = ("queue.file", "queue.type", "queue.pages", "queue.status")

    def __init__(self, translate: Translator) -> None:
        super().__init__()
        self.translate = translate
        self.entries: list[Entry] = []

    # -- contents ----------------------------------------------------------

    def add(self, paths: Iterable[Path]) -> list[Entry]:
        known = {str(entry.path).lower() for entry in self.entries}
        fresh = []
        for path in paths:
            key = str(path).lower()
            if key not in known:
                known.add(key)
                fresh.append(Entry(path))
        if fresh:
            start = len(self.entries)
            self.beginInsertRows(QModelIndex(), start, start + len(fresh) - 1)
            self.entries += fresh
            self.endInsertRows()
        return fresh

    def remove(self, rows: Iterable[int]) -> None:
        for row in sorted(set(rows), reverse=True):
            if self.entries[row].state not in ACTIVE:
                self.beginRemoveRows(QModelIndex(), row, row)
                del self.entries[row]
                self.endRemoveRows()

    def changed(self, entry: Entry) -> None:
        if entry in self.entries:
            row = self.entries.index(entry)
            self.dataChanged.emit(self.index(row, 0), self.index(row, len(self.COLUMNS) - 1))

    def by_id(self, identity: Any) -> Entry | None:
        return next((entry for entry in self.entries if entry.id == identity), None)

    def by_path(self, path: str) -> list[Entry]:
        return [entry for entry in self.entries if str(entry.path) == path]

    def next_waiting(self) -> Entry | None:
        return next((entry for entry in self.entries if entry.state is State.WAITING), None)

    def count(self, *states: State) -> int:
        return sum(entry.state in states for entry in self.entries)

    def retranslate(self) -> None:
        self.layoutChanged.emit()
        self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, len(self.COLUMNS) - 1)

    # -- Qt ----------------------------------------------------------------

    def rowCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self.entries)

    def columnCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: B008
        return len(self.COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.translate(self.COLUMNS[section])
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index: _Index, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        entry = self.entries[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return self._text(entry, index.column())
        if role == Qt.ItemDataRole.ToolTipRole:
            return entry.message if index.column() == 3 and entry.message else str(entry.path)
        if role == Qt.ItemDataRole.ForegroundRole and index.column() == 3:
            colour = "#8a5a00" if entry.state is State.DONE and entry.warnings else _COLOURS.get(entry.state, theme.INDIGO)
            return QBrush(QColor(colour))
        return None

    def _text(self, entry: Entry, column: int) -> str:
        if column == 0:
            return entry.path.name
        if column == 1:
            return self.translate("queue.image") if is_image(entry.path) else "PDF"
        if column == 2:
            return self.translate.number(entry.pages) if entry.pages is not None else ""
        return self.status(entry)

    def status(self, entry: Entry) -> str:
        if entry.state is State.READING and entry.total:
            return self.translate("status.reading", done=entry.done, total=entry.total)
        if entry.state is State.DONE:
            return self.translate("status.done_warnings" if entry.warnings else "status.done")
        key = {
            State.WAITING: "waiting",
            State.CHECKING: "checking",
            State.READING: "checking",
            State.SAVING: "saving",
            State.FAILED: "failed",
            State.CANCELLED: "cancelled",
        }[entry.state]
        return self.translate(f"status.{key}")
