"""The separate updater program.

It replaces Bangla OCR Studio while that is closed, checks the new version,
and starts it again. If anything goes wrong it puts the old version back and
starts that instead. Only the standard library is used.
"""

from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.core.processes import FileLock, wait_for_exit
from app.updates.archive import tree_digest
from app.updates.transaction import RecoveryFailed, Transaction, TransactionFailed

log = logging.getLogger("app.updates")

IS_WINDOWS = sys.platform == "win32"
WAIT_FOR_PROGRAM = 90
CHECK_TIMEOUT = 300
NO_WINDOW = 0x08000000

_FATAL = {
    "bn": (
        "আপডেট সম্পূর্ণ হয়নি এবং আগের সংস্করণও পুরোপুরি ফেরানো যায়নি। অনুগ্রহ করে Bangla OCR Studio আবার ইনস্টল করুন। "
        "আপনার সেটিংস ও আউটপুট ফাইল অক্ষত আছে।"
    ),
    "en": (
        "The update did not finish and the previous version could not be fully restored. Please install Bangla OCR "
        "Studio again. Your settings and finished files are not affected."
    ),
}


def _environment() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _configure_logging(transaction: Transaction) -> None:
    folder = transaction.journal.parents[2].parent / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        folder / "updater.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


def _check(command: list[str]) -> None:
    result = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=CHECK_TIMEOUT,
        env=_environment(),
        creationflags=NO_WINDOW if IS_WINDOWS else 0,
        check=False,
    )
    if result.returncode != 0:
        output = (result.stdout or result.stderr).decode("utf-8", "replace")
        raise RuntimeError(f"{Path(command[0]).name} {command[-1]} ended with {result.returncode}. {output[-1500:]}")


def _checks(transaction: Transaction) -> list[list[str]]:
    given = transaction.data.get("checks")
    if given is not None:
        return given
    suffix = ".exe" if IS_WINDOWS else ""
    app = transaction.app_dir
    return [
        [str(app / f"BanglaOCRWorker{suffix}"), "health-check"],
        [str(app / f"BanglaOCRStudio{suffix}"), "--smoke-test"],
    ]


def _run_checks(transaction: Transaction) -> None:
    for command in _checks(transaction):
        _check(command)


def _update_uninstall_entry(transaction: Transaction) -> None:
    """Show the new version in Windows' list of installed apps."""
    if not IS_WINDOWS:
        return
    version = next((c["to"] for c in transaction.data["components"] if c["id"] == "app"), "")
    if not version:
        return
    import winreg

    base = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as root:
            names = [winreg.EnumKey(root, i) for i in range(winreg.QueryInfoKey(root)[0])]
    except OSError:  # nothing is installed for this user, so this is the portable version
        return
    for name in names:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{base}\{name}") as key:
                location, _ = winreg.QueryValueEx(key, "InstallLocation")
        except OSError:  # another program's entry, without this value or closed to us
            continue
        if location and Path(location) == transaction.app_dir:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{base}\{name}", 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, version)
            except OSError:
                log.warning("The list of installed apps was not updated", exc_info=True)


def _run_again_after_power_cut(transaction: Transaction, enabled: bool) -> None:
    """Have Windows finish the recovery if the computer turns off right now."""
    if not IS_WINDOWS:
        return
    import winreg

    path, name = r"Software\Microsoft\Windows\CurrentVersion\RunOnce", "BanglaOCRStudioRecovery"
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
            if enabled:
                command = [sys.executable, "--transaction", str(transaction.journal), "--recover"]
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, subprocess.list2cmdline(command))
            else:
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
    except OSError:
        log.warning("The recovery entry could not be changed", exc_info=True)


def _write_result(transaction: Transaction, status: str, error: str = "") -> None:
    target = transaction.journal.parents[2] / "last-result.json"
    data = {
        "id": transaction.id,
        "status": status,
        "error": error,
        "kind": transaction.data.get("kind", "update"),
        "components": [item["id"] for item in transaction.data["components"]],
        "changes": transaction.describe(),
    }
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _restart(transaction: Transaction) -> None:
    command: list[str] = transaction.data.get("restart") or []
    if command:
        log.info("Starting %s", command[0])
        options: dict[str, Any] = {"creationflags": 0x00000008} if IS_WINDOWS else {"start_new_session": True}
        subprocess.Popen(
            command,
            cwd=Path(command[0]).parent,
            env=_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **options,
        )


def _tell_user(transaction: Transaction) -> None:
    text = _FATAL.get(transaction.data.get("language", "en"), _FATAL["en"])
    if IS_WINDOWS:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "Bangla OCR Studio", 0x10)
    else:
        print(text, file=sys.stderr)


def run(journal: Path, *, recover: bool = False) -> int:
    transaction = Transaction(journal)
    _configure_logging(transaction)
    if recover and not transaction.unfinished:
        return 0
    log.info("Update %s: %s", transaction.id, transaction.describe())
    pid = int(transaction.data.get("wait_pid") or 0)
    if not recover and pid and not wait_for_exit(pid, WAIT_FOR_PROGRAM):
        log.error("The program did not close")
        _write_result(transaction, "failed", "The program did not close.")
        return 2
    lock = FileLock(transaction.journal.parents[2] / "update.lock")
    if not lock.acquire():
        log.error("Another update is running")
        return 5
    try:
        if recover:
            transaction.roll_back()
            _write_result(transaction, "restored", "The computer was turned off during the update.")
        else:
            _run_again_after_power_cut(transaction, True)
            transaction.check_staged(tree_digest)
            transaction.apply(lambda: _run_checks(transaction))
            _update_uninstall_entry(transaction)
            _write_result(transaction, "installed")
        status = 0
    except RecoveryFailed as exc:
        log.critical("Recovery failed: %s", exc)
        _write_result(transaction, "broken", str(exc))
        _tell_user(transaction)
        return 3
    except TransactionFailed as exc:
        _write_result(transaction, "restored", str(exc))
        status = 1
    finally:
        lock.release()
    _run_again_after_power_cut(transaction, False)
    _restart(transaction)
    return status


def main() -> None:
    parser = argparse.ArgumentParser(prog="BanglaOCRUpdater")
    parser.add_argument("--transaction", type=Path, required=True)
    parser.add_argument("--recover", action="store_true")
    arguments = parser.parse_args()
    try:
        sys.exit(run(arguments.transaction, recover=arguments.recover))
    except SystemExit:
        raise
    except BaseException:
        log.critical("The updater stopped unexpectedly", exc_info=True)
        sys.exit(4)
