"""Log files for every process. Nothing is ever sent anywhere."""

from __future__ import annotations

import logging
import logging.handlers
import sys

from app.paths import Layout

FORMAT = "%(asctime)s %(levelname)-7s %(process)d %(name)s: %(message)s"


def configure(where: Layout, name: str, *, to_stderr: bool = False) -> None:
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
    root.setLevel(logging.INFO)
    formatter = logging.Formatter(FORMAT)
    try:
        where.logs_dir.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = logging.handlers.RotatingFileHandler(
            where.logs_dir / f"{name}.log", maxBytes=2_000_000, backupCount=4, encoding="utf-8", delay=True
        )
        handler.setFormatter(formatter)
        root.addHandler(handler)
    except OSError:
        to_stderr = sys.stderr is not None
    if to_stderr and sys.stderr is not None:
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(formatter)
        stream.setLevel(logging.WARNING)
        stream.addFilter(logging.Filter("app"))  # libraries' messages are in the log file
        root.addHandler(stream)
    for chatty in ("pdfminer", "PIL", "fontTools", "img2pdf", "pikepdf"):
        logging.getLogger(chatty).setLevel(logging.ERROR)
    logging.captureWarnings(True)

    def log_crash(kind, value, trace):  # type: ignore[no-untyped-def]
        logging.getLogger("app").critical("Unhandled error", exc_info=(kind, value, trace))

    sys.excepthook = log_crash
