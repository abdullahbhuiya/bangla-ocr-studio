"""Replace components as one unit: everything works afterwards, or nothing changed.

Files are never overwritten. The current version is renamed into a backup
folder and the new one is renamed into place, on the same drive, so each step
takes an instant. A journal records the progress. If anything fails, even the
power, the journal is enough to put the previous version back.

This module uses only the standard library because the separate updater program
shares it.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger("app.updates")

STAGED = "staged"
APPLYING = "applying"
VERIFYING = "verifying"
COMMITTED = "committed"
ROLLED_BACK = "rolled_back"

REGISTRY = "component-registry.json"
BACKUP_FOLDER = ".backup"
INCOMING_FOLDER = ".incoming"
_UNFINISHED = (APPLYING, VERIFYING)

Verify = Callable[[], None]


class TransactionFailed(Exception):
    """The update was not installed. The previous version is back in place."""


class RecoveryFailed(Exception):
    """The previous version could not be put back completely."""


def _write_json(path: Path, data: Any) -> None:
    temporary = path.with_name(path.name + ".new")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def _rename(source: Path, target: Path, patience: float = 20.0) -> None:
    """Rename, waiting for virus scanners and closing programs to let go."""
    deadline, pause = time.monotonic() + patience, 0.1
    while True:
        try:
            os.rename(source, target)
            return
        except PermissionError:
            if time.monotonic() > deadline:
                raise
            time.sleep(pause)
            pause = min(pause * 1.6, 1.5)


def _remove(path: Path) -> None:
    def make_writable(action: Callable[..., Any], name: str, error: BaseException) -> None:
        os.chmod(name, 0o700)
        action(name)

    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, onexc=make_writable)
    elif os.path.lexists(path):
        path.unlink()


class Transaction:
    """One update, described completely by its journal file."""

    def __init__(self, journal: Path) -> None:
        self.journal = journal
        self.data: dict[str, Any] = json.loads(journal.read_text(encoding="utf-8"))

    @classmethod
    def create(
        cls, folder: Path, app_dir: Path, components: list[dict[str, Any]], *, kind: str = "update"
    ) -> Transaction:
        """Describe an update whose files wait under ``folder/files``.

        Each component is ``{"id", "from", "to", "paths": {path: digest},
        "entry": registry record}``. A digest of ``None`` means that the path
        is to be removed, which happens when a restore takes back a part that
        the last update added.
        """
        journal = folder / "transaction.json"
        _write_json(
            journal,
            {
                "schema": 1,
                "id": folder.name,
                "kind": kind,
                "app_dir": str(app_dir),
                "state": STAGED,
                "components": components,
                "moved": [],
                "error": "",
            },
        )
        return cls(journal)

    # -- locations ---------------------------------------------------------

    @property
    def id(self) -> str:
        return str(self.data["id"])

    @property
    def state(self) -> str:
        return str(self.data["state"])

    @property
    def unfinished(self) -> bool:
        return self.state in _UNFINISHED

    @property
    def app_dir(self) -> Path:
        return Path(self.data["app_dir"])

    @property
    def files(self) -> Path:
        return self.journal.parent / "files"

    @property
    def backup(self) -> Path:
        return self.app_dir / BACKUP_FOLDER / self.id

    @property
    def incoming(self) -> Path:
        return self.app_dir / INCOMING_FOLDER / self.id

    @property
    def paths(self) -> list[str]:
        return [path for item in self.data["components"] for path in item["paths"]]

    def _save(self, **changes: Any) -> None:
        self.data.update(changes)
        _write_json(self.journal, self.data)

    # -- installing --------------------------------------------------------

    def check_staged(self, digest: Callable[[Path], str]) -> None:
        """Make sure the waiting files are still the ones that were verified."""
        for item in self.data["components"]:
            for path, expected in item["paths"].items():
                if expected is not None and digest(self.files / path) != expected:
                    raise TransactionFailed(f"{path} changed after it was checked")

    def apply(self, verify: Verify) -> None:
        """Install, verify, and keep the result only if it works."""
        try:
            self._bring_to_same_drive()
            self._save(state=APPLYING)
            self.backup.mkdir(parents=True, exist_ok=True)
            registry = self.app_dir / REGISTRY
            if registry.exists():
                shutil.copy2(registry, self.backup / REGISTRY)
            for path in self.paths:
                self._swap(path)
            self._update_registry(registry)
            self._save(state=VERIFYING)
            verify()
        except BaseException as exc:
            log.error("Update %s failed; restoring the previous version", self.id, exc_info=True)
            self._save(error=f"{type(exc).__name__}: {exc}")
            self.roll_back()
            raise TransactionFailed(str(exc)) from exc
        _write_json(self.backup / "contents.json", {"id": self.id, "components": self._previous_entries()})
        self._save(state=COMMITTED)
        log.info("Update %s installed: %s", self.id, self.describe())
        self._clean_up()

    def describe(self) -> str:
        return ", ".join(f"{c['id']} {c['from'] or '-'} to {c['to']}" for c in self.data["components"])

    def _bring_to_same_drive(self) -> None:
        """Renaming only works within one drive, and only it is instant."""
        _remove(self.incoming)
        for path in self.paths:
            source, target = self.files / path, self.incoming / path
            if not os.path.lexists(source):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.rename(source, target)
            except OSError:
                if source.is_dir():
                    shutil.copytree(source, target)
                else:
                    shutil.copy2(source, target)

    def _swap(self, path: str) -> None:
        current, saved, new = self.app_dir / path, self.backup / path, self.incoming / path
        saved.parent.mkdir(parents=True, exist_ok=True)
        current.parent.mkdir(parents=True, exist_ok=True)
        existed = os.path.lexists(current)
        self._save(moved=[*self.data["moved"], {"path": path, "existed": existed}])  # written before acting
        if existed:
            _rename(current, saved)
        if os.path.lexists(new):
            _rename(new, current)

    def _update_registry(self, registry: Path) -> None:
        data = json.loads(registry.read_text(encoding="utf-8"))
        now = datetime.now(UTC).isoformat(timespec="seconds")
        for item in self.data["components"]:
            if item["entry"] is None:
                data["components"].pop(item["id"], None)
            else:
                data["components"][item["id"]] = {**item["entry"], "installed_at": now}
        _write_json(registry, data)

    def _previous_entries(self) -> dict[str, Any]:
        saved = json.loads((self.backup / REGISTRY).read_text(encoding="utf-8"))["components"]
        return {c["id"]: {"entry": saved.get(c["id"]), "paths": list(c["paths"])} for c in self.data["components"]}

    def _clean_up(self) -> None:
        for leftover in (self.files, self.incoming):
            try:
                _remove(leftover)
            except OSError:
                log.warning("Could not delete %s", leftover)
        for older in list((self.app_dir / BACKUP_FOLDER).iterdir()):
            if older.name != self.id:  # one step back is kept for recovery
                try:
                    _remove(older)
                except OSError:
                    log.warning("Could not delete %s", older)

    # -- undoing -----------------------------------------------------------

    def roll_back(self) -> None:
        """Put the previous version back. Safe to repeat after an interruption."""
        problems = []
        for step in reversed(self.data["moved"]):
            current, saved = self.app_dir / step["path"], self.backup / step["path"]
            try:
                if os.path.lexists(saved):
                    if os.path.lexists(current):
                        discarded = self.incoming / "failed" / step["path"]
                        discarded.parent.mkdir(parents=True, exist_ok=True)
                        _remove(discarded)
                        _rename(current, discarded)
                    _rename(saved, current)
                elif not step["existed"] and os.path.lexists(current):
                    _remove(current)
            except OSError as exc:
                log.critical("Could not restore %s", step["path"], exc_info=True)
                problems.append(f"{step['path']}: {exc}")
        saved_registry = self.backup / REGISTRY
        if saved_registry.exists():
            shutil.copy2(saved_registry, self.app_dir / (REGISTRY + ".new"))
            os.replace(self.app_dir / (REGISTRY + ".new"), self.app_dir / REGISTRY)
        if problems:
            self._save(error="; ".join([self.data["error"], *problems]))
            raise RecoveryFailed("; ".join(problems))
        self._save(state=ROLLED_BACK, moved=[])
        for leftover in (self.incoming, self.backup, self.files):
            try:
                _remove(leftover)
            except OSError:
                log.warning("Could not delete %s", leftover)
        log.info("Update %s was undone", self.id)


def find_unfinished(updates_dir: Path) -> list[Transaction]:
    """Updates that a crash or power cut interrupted."""
    found = []
    for journal in sorted(updates_dir.glob("staging/*/transaction.json")):
        try:
            transaction = Transaction(journal)
            if transaction.unfinished:
                found.append(transaction)
        except (OSError, ValueError, KeyError):
            log.warning("Ignored unreadable journal %s", journal)
    return found


def available_backup(app_dir: Path) -> dict[str, Any] | None:
    """The version that "Restore previous version" would bring back."""
    folder = app_dir / BACKUP_FOLDER
    if not folder.is_dir():
        return None
    for entry in sorted(folder.iterdir(), reverse=True):
        contents = entry / "contents.json"
        if contents.is_file():
            try:
                return {"folder": entry, **json.loads(contents.read_text(encoding="utf-8"))}
            except (OSError, ValueError):
                log.warning("Ignored unreadable backup %s", entry)
    return None
