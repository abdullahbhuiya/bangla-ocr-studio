"""Start the window."""

from __future__ import annotations

import argparse
import hashlib
import logging
import multiprocessing
import sys
from pathlib import Path

from app.version import APP_ID, APP_NAME, APP_VERSION

log = logging.getLogger("app")


def _set_taskbar_identity() -> None:
    """Group the window under its own taskbar button."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


def _announce_running() -> None:
    """Let the setup program see that the window is open. Windows removes the mark when the program ends."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.CreateMutexW(None, False, f"{APP_ID}.Running")


class SingleInstance:
    """Lets a second start hand its files to the window that is already open."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.server = None

    def hand_over(self, files: list[str]) -> bool:
        from PySide6.QtNetwork import QLocalSocket

        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if not socket.waitForConnected(500):
            return False
        socket.write("\n".join(["show", *files]).encode("utf-8"))
        socket.waitForBytesWritten(1000)
        socket.disconnectFromServer()
        return True

    def listen(self, window) -> None:  # type: ignore[no-untyped-def]
        from PySide6.QtNetwork import QLocalServer

        QLocalServer.removeServer(self.name)
        self.server = QLocalServer(window)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.listen(self.name)

        def arrived() -> None:
            socket = self.server.nextPendingConnection()
            socket.readyRead.connect(lambda: read(socket))
            socket.disconnected.connect(socket.deleteLater)

        def read(socket) -> None:  # type: ignore[no-untyped-def]
            _, *names = bytes(socket.readAll().data()).decode("utf-8", "replace").split("\n")
            window._come_forward()
            if names:
                window.add_paths([Path(name) for name in names])

        self.server.newConnection.connect(arrived)


def main() -> None:
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(prog="BanglaOCRStudio", description=f"{APP_NAME} {APP_VERSION}")
    parser.add_argument("files", nargs="*", help="PDF and image files to add")
    parser.add_argument("--smoke-test", action="store_true", help="open the window, close it again and report")
    arguments, _ = parser.parse_known_args()

    from app.logging_setup import configure
    from app.paths import layout

    where = layout()
    where.ensure_user_dirs()
    configure(where, "window")
    _set_taskbar_identity()

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from app.gui import theme

    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setQuitOnLastWindowClosed(True)
    theme.apply(app, where)

    identity = hashlib.sha256(str(where.config_dir).encode("utf-8")).hexdigest()[:16]
    single = SingleInstance(f"{APP_ID}-{identity}")  # one window per user profile or portable folder
    files = [str(Path(name).resolve()) for name in arguments.files]
    if not arguments.smoke_test and single.hand_over(files):
        return

    from app.gui.main_window import MainWindow
    from app.gui.updates import recover_at_startup

    log.info("%s %s started from %s", APP_NAME, APP_VERSION, where.app_dir)
    window = MainWindow(where)
    if arguments.smoke_test:
        window.show()
        QTimer.singleShot(1200, app.quit)
        code = app.exec()
        log.info("Smoke test finished")
        sys.exit(code)
    if not recover_at_startup(window):
        return
    single.listen(window)
    if not where.portable:
        _announce_running()
    window.show()
    if files:
        window.add_paths([Path(name) for name in files])
    window.updates.at_startup()
    code = app.exec()
    window.runner.stop_processes()
    log.info("Closed")
    sys.exit(code)


if __name__ == "__main__":
    main()
