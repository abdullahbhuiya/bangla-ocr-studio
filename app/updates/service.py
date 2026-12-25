"""Check for updates, download them, install them.

The window calls this from a background thread. Components are installed by
the running program; the program itself is replaced by the separate updater,
which starts after this process has ended.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from app.core.processes import FileLock
from app.paths import IS_FROZEN, IS_WINDOWS, UPDATER_EXE, Layout, worker_command
from app.updates import compat, errors, registry, signing
from app.updates.archive import tree_digest, unpack
from app.updates.compat import UpdatePlan
from app.updates.components import component, display_order
from app.updates.downloader import download, fetch_small, require_https
from app.updates.manifest import MAX_MANIFEST_BYTES, Manifest, Release, parse_manifest
from app.updates.transaction import RecoveryFailed, Transaction, TransactionFailed, available_backup, find_unfinished
from app.updates.trusted_keys import TRUSTED_KEYS

log = logging.getLogger("app.updates")

HEALTH_TIMEOUT = 300


class State(StrEnum):
    UP_TO_DATE = "up_to_date"
    AVAILABLE = "available"
    NOT_INSTALLED = "not_installed"
    BLOCKED = "blocked"
    DOWNLOADING = "downloading"
    VERIFYING = "verifying"
    INSTALLING = "installing"
    RESTART = "restart"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class ComponentStatus:
    id: str
    state: State
    installed: str = ""
    available: str = ""
    release: Release | None = None
    details: dict[str, str] = field(default_factory=dict)
    conflicts: list[compat.Conflict] = field(default_factory=list)


@dataclass(slots=True)
class CheckResult:
    manifest: Manifest
    components: list[ComponentStatus]
    plan: UpdatePlan  # what "Update All" would install

    @property
    def count(self) -> int:
        return len(self.plan.releases)


# component, state, bytes done, bytes in total
Notify = Callable[[str, State, int, int], None]


def _ignore(name: str, state: State, done: int, total: int) -> None:
    return None


class UpdateService:
    def __init__(
        self,
        layout: Layout,
        manifest_url: str,
        *,
        channel: str = "stable",
        trusted_keys: Mapping[str, str] = TRUSTED_KEYS,
        now: Callable[[], datetime] | None = None,
        verify: Callable[[Transaction], None] | None = None,
    ) -> None:
        self.layout = layout
        self.manifest_url = manifest_url.strip()
        self.channel = channel
        self.trusted_keys = trusted_keys
        self._now = now
        self._verify = verify or self.health_check
        self.cancelled = False

    # -- checking ----------------------------------------------------------

    @property
    def _memory_file(self) -> Path:
        return self.layout.updates_dir / "last-manifest.json"

    def _highest_seen(self) -> int:
        try:
            return int(json.loads(self._memory_file.read_text(encoding="utf-8"))["manifest_version"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0

    def fetch_manifest(self) -> Manifest:
        """Download, authenticate and read the manifest, in that order."""
        if not self.manifest_url:
            raise errors.NotConfigured()
        require_https(self.manifest_url)
        signer = None
        for attempt in (1, 2):  # a release published between two requests can mix old and new
            raw = fetch_small(self.manifest_url, MAX_MANIFEST_BYTES)
            signature = fetch_small(self.manifest_url + ".sig", 20_000)
            try:
                signer = signing.verify(raw, signature, self.trusted_keys)
                break
            except errors.SignatureInvalid:
                if attempt == 2:
                    raise
                time.sleep(1)
        manifest = parse_manifest(raw, now=self._now() if self._now else None)
        highest = self._highest_seen()
        if manifest.number < highest:
            raise errors.ManifestOutdated(f"manifest {manifest.number} is older than {highest}")
        self.layout.updates_dir.mkdir(parents=True, exist_ok=True)
        registry.write_json(self._memory_file, {"manifest_version": manifest.number})
        log.info("Manifest %d accepted, signed by %s", manifest.number, signer)
        return manifest

    def check(self) -> CheckResult:
        manifest = self.fetch_manifest()
        installed = registry.load(self.layout.registry_file)
        return self.evaluate(manifest, installed)

    def evaluate(self, manifest: Manifest, installed: registry.Registry) -> CheckResult:
        offered = compat.candidates(manifest, installed, self.channel)
        plan = compat.plan_all(manifest, installed, self.channel)
        planned = {release.component: release for release in plan.releases}
        statuses = []
        for name in sorted({*installed.components, *offered}, key=display_order):
            current = installed.components.get(name)
            release = planned.get(name) or (offered[name][0] if name in offered else None)
            status = ComponentStatus(
                name,
                State.UP_TO_DATE,
                installed=current.shown_version if current else "",
                available=release.shown_version if release else current.shown_version if current else "",
                release=release,
                details=release.details if release else dict(current.details) if current else {},
            )
            if name in planned:
                status.state = State.AVAILABLE
            elif release is not None:
                possible = compat.plan_components(manifest, installed, self.channel, [name])
                if possible is None:
                    status.state = State.BLOCKED
                    status.conflicts = compat.why_not(manifest, installed, self.channel, name)
                else:
                    status.state = State.NOT_INSTALLED if current is None else State.AVAILABLE
            statuses.append(status)
        return CheckResult(manifest, statuses, plan)

    def plan_for(self, manifest: Manifest, wanted: list[str]) -> UpdatePlan:
        """Updates for some parts, plus whatever they cannot work without."""
        installed = registry.load(self.layout.registry_file)
        plan = compat.plan_components(manifest, installed, self.channel, wanted)
        if plan is None:
            blocked = [c for name in wanted for c in compat.why_not(manifest, installed, self.channel, name)]
            raise errors.Incompatible("; ".join(f"{c.component} needs {c.needs} {c.rule}" for c in blocked))
        return plan

    # -- downloading and staging -------------------------------------------

    def cancel(self) -> None:
        self.cancelled = True

    def _check_cancelled(self) -> None:
        if self.cancelled:
            raise errors.UpdateCancelled()

    def prepare(self, plan: UpdatePlan, notify: Notify = _ignore) -> Transaction:
        """Download, verify and unpack every package without touching the program."""
        installed = registry.load(self.layout.registry_file)
        changes = {release.component: release for release in plan.releases}
        broken = compat.conflicts(installed, changes)
        if broken:
            raise errors.Incompatible("; ".join(f"{c.component} needs {c.needs} {c.rule}" for c in broken))

        self.clear_old_staging()
        folder = self.layout.updates_dir / "staging" / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"
        packages = {}
        for release in plan.releases:  # everything is downloaded before anything is unpacked
            target = self.layout.updates_dir / "downloads" / f"{release.component}-{release.version}.zip"
            packages[release.component] = target
            if not target.exists() or tree_digest(target) != release.sha256:

                def progress(done: int, total: int, name: str = release.component) -> None:
                    notify(name, State.DOWNLOADING, done, total)

                download(release.url, target, release.size, release.sha256, progress, self._check_cancelled)
            notify(release.component, State.VERIFYING, release.size, release.size)

        staged = []
        for release in sorted(plan.releases, key=lambda r: component(r.component).order):
            self._check_cancelled()
            unpack(packages[release.component], folder / "files", release.component, release.unpacked_size)
            current = installed.components.get(release.component)
            staged.append(
                {
                    "id": release.component,
                    "from": str(current.version) if current else "",
                    "to": str(release.version),
                    "paths": {
                        path: tree_digest(folder / "files" / path)
                        for path in component(release.component).paths
                        if (folder / "files" / path).exists()
                    },
                    "entry": registry.entry_for(release, ""),
                }
            )
        transaction = Transaction.create(folder, self.layout.app_dir, staged)
        for target in packages.values():
            target.unlink(missing_ok=True)
        return transaction

    def clear_old_staging(self) -> None:
        for folder in (self.layout.updates_dir / "staging").glob("*"):
            journal = folder / "transaction.json"
            try:
                if journal.exists() and Transaction(journal).unfinished:
                    continue
            except (OSError, ValueError, KeyError):
                pass
            shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(self.layout.updates_dir / "runner", ignore_errors=True)

    # -- installing --------------------------------------------------------

    def lock(self) -> FileLock:
        """Held by whichever process is changing the program's files."""
        return FileLock(self.layout.updates_dir / "update.lock")

    @staticmethod
    def needs_restart(transaction: Transaction) -> bool:
        return any(component(item["id"]).needs_restart for item in transaction.data["components"])

    def install(self, transaction: Transaction, notify: Notify = _ignore) -> None:
        """Install components while the window stays open. The OCR process must be stopped."""
        for item in transaction.data["components"]:
            notify(item["id"], State.INSTALLING, 0, 0)
        try:
            with self.lock():
                transaction.check_staged(tree_digest)
                transaction.apply(lambda: self._verify(transaction))
        except BlockingIOError as exc:
            raise errors.Busy() from exc
        except RecoveryFailed as exc:
            raise errors.RollbackFailed(str(exc)) from exc
        except TransactionFailed as exc:
            raise errors.InstallFailed(str(exc)) from exc
        for item in transaction.data["components"]:
            notify(item["id"], State.UP_TO_DATE, 0, 0)

    def health_check(self, transaction: Transaction | None = None) -> None:
        """Run the installed OCR process on a small sample."""
        result = subprocess.run(
            [*worker_command(self.layout), "health-check"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=HEALTH_TIMEOUT,
            creationflags=0x08000000 if IS_WINDOWS else 0,
            env=clean_environment(),
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"the updated components did not pass the check. {_failed_checks(result.stdout)}")

    def hand_over(self, transaction: Transaction, restart: list[str], language: str) -> None:
        """Start the updater, which waits for this process to end."""
        transaction._save(restart=restart, wait_pid=os.getpid(), language=language)
        runner = self.layout.updates_dir / "runner" / transaction.id
        if IS_FROZEN:
            # A copy runs, so that the installed updater can itself be replaced.
            shutil.copytree(self.layout.updater_dir, runner)
            command = [str(runner / UPDATER_EXE)]
        else:
            runner.mkdir(parents=True, exist_ok=True)
            command = [sys.executable, str(Path(__file__).resolve().parents[2] / "updater.py")]
        command += ["--transaction", str(transaction.journal)]
        log.info("Handing update %s to the updater", transaction.id)
        if IS_WINDOWS and not _writable(self.layout.app_dir):
            _start_as_administrator(command, runner)
            return
        flags = 0x00000008 | 0x00000200 if IS_WINDOWS else 0  # DETACHED_PROCESS, NEW_PROCESS_GROUP
        subprocess.Popen(
            command,
            cwd=runner,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            env=clean_environment(),
            close_fds=True,
            start_new_session=not IS_WINDOWS,
        )

    # -- recovery ----------------------------------------------------------

    def recover_interrupted(self) -> list[str]:
        """Undo updates that a crash or power cut left half done."""
        undone = []
        for transaction in find_unfinished(self.layout.updates_dir):
            try:
                with self.lock():
                    transaction.roll_back()
            except BlockingIOError as exc:
                raise errors.Busy() from exc
            except RecoveryFailed as exc:
                raise errors.RollbackFailed(str(exc)) from exc
            undone.append(transaction.describe())
        return undone

    def previous_version(self) -> dict[str, Any] | None:
        return available_backup(self.layout.app_dir)

    def prepare_restore(self) -> Transaction:
        """Go back one update. This is the only way to install an older version."""
        saved = available_backup(self.layout.app_dir)
        if saved is None:
            raise errors.InstallFailed("There is no previous version to restore.")
        installed = registry.load(self.layout.registry_file)
        folder = self.layout.updates_dir / "staging" / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"
        staged = []
        for name, item in saved["components"].items():
            paths: dict[str, str | None] = {}
            for path in item["paths"]:
                source, target = saved["folder"] / path, folder / "files" / path
                paths[path] = None
                if source.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if source.is_dir():
                        shutil.copytree(source, target)
                    else:
                        shutil.copy2(source, target)
                    paths[path] = tree_digest(target)
            current, entry = installed.components.get(name), item["entry"]
            staged.append(
                {
                    "id": name,
                    "from": str(current.version) if current else "",
                    "to": entry["version"] if entry else "",
                    "paths": paths,
                    "entry": entry,
                }
            )
        return Transaction.create(folder, self.layout.app_dir, staged, kind="restore")


def _failed_checks(output: bytes) -> str:
    try:
        checks = json.loads(output)["checks"]
        return "; ".join(f"{name}: {check['detail']}" for name, check in checks.items() if not check["ok"])[:1000]
    except (ValueError, KeyError, TypeError):
        return output.decode("utf-8", "replace")[-500:]


def clean_environment() -> dict[str, str]:
    """Environment for starting another program built like this one."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _writable(folder: Path) -> bool:
    probe = folder / f".write-test-{os.getpid()}"
    try:
        probe.touch()
        probe.unlink()
        return True
    except OSError:
        return False


def _start_as_administrator(command: list[str], folder: Path) -> None:
    """Ask for permission, only when the program is in a protected folder."""
    import ctypes

    arguments = subprocess.list2cmdline(command[1:])
    code = ctypes.windll.shell32.ShellExecuteW(None, "runas", command[0], arguments, str(folder), 1)
    if code <= 32:
        raise errors.InstallFailed("Permission to change the program folder was not given.")
