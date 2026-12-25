"""The OCR process as the window sees it: JSON lines in, JSON lines out.

Requests: ``process``, ``probe``, ``cancel``, ``shutdown``.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import sys
import threading
from pathlib import Path
from typing import Any

from app.core import errors
from app.core.jobs import OcrOptions, is_image, is_supported
from app.paths import Layout
from app.workers.children import end_now

log = logging.getLogger("app.worker")

EXIT_CANCELLED = 3


class Channel:
    """The connection to the window: private copies of stdin and stdout.

    Anything a library prints goes to stderr instead, so it cannot be mistaken
    for an event. The programs we start get an empty stdin. If Tesseract shared
    the pipe that is being read here, Windows would let neither of them go on.
    """

    def __init__(self) -> None:
        self.requests = os.fdopen(os.dup(0), "rb")
        empty = os.open(os.devnull, os.O_RDONLY)
        os.dup2(empty, 0)
        os.close(empty)
        self._stream = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
        os.dup2(2, 1)
        if sys.platform == "win32":
            import ctypes
            import msvcrt

            kernel = ctypes.WinDLL("kernel32")
            kernel.SetStdHandle.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
            for descriptor, name in ((0, -10), (1, -11)):  # what child processes inherit
                kernel.SetStdHandle(name & 0xFFFFFFFF, msvcrt.get_osfhandle(descriptor))
        self._lock = threading.Lock()

    def send(self, event: str, **data: Any) -> None:
        line = json.dumps({"event": event, **data}, ensure_ascii=False)
        with self._lock:
            try:
                self._stream.write(line + "\n")
                self._stream.flush()
            except (OSError, ValueError):  # the window is gone
                end_now(1)


def probe(path: Path) -> dict[str, Any]:
    """Page count for the queue, without starting OCR."""
    if not path.is_file():
        raise errors.FileMissing(name=path.name)
    if not is_supported(path):
        raise errors.UnsupportedFile(name=path.name)
    if is_image(path):
        from PIL import Image, UnidentifiedImageError

        try:
            with Image.open(path) as image:
                return {"pages": getattr(image, "n_frames", 1)}
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
            raise errors.DamagedFile(str(exc)) from exc
    from app.pdf.inspect import count_pages

    return {"pages": count_pages(path)}


class Server:
    def __init__(self, layout: Layout) -> None:
        from app.workers.pipeline import CancelToken

        self.layout = layout
        self.channel = Channel()
        self.requests: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.token = CancelToken()
        self.job: Any = None

    def run(self) -> int:
        threading.Thread(target=self._listen, name="requests", daemon=True).start()
        self.channel.send("ready", pid=os.getpid())
        while (request := self.requests.get()) is not None:
            handler = {"process": self._process, "probe": self._probe}.get(str(request.get("cmd")))
            if handler:
                handler(request)
        return 0

    def _listen(self) -> None:
        try:
            for raw in self.channel.requests:
                try:
                    request = json.loads(raw)
                except ValueError:
                    log.warning("Ignored a malformed request")
                    continue
                if request.get("cmd") == "cancel":
                    self._cancel()
                elif request.get("cmd") == "shutdown":
                    break
                else:
                    self.requests.put(request)
        except OSError:  # without requests this process is of no use; the window starts another
            log.exception("The connection to the window was lost")
            end_now(1)
        self.requests.put(None)
        if self.job is not None:  # the window closed while a document was open
            self._cancel()

    def _cancel(self) -> None:
        """Stop at once. Finished files stay; unfinished ones are removed."""
        self.token.cancel()
        if self.token.commit.acquire(timeout=5):
            for part in list(getattr(self.job, "partial_files", [])):
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    pass
        self.channel.send("cancelled")
        logging.shutdown()
        end_now(EXIT_CANCELLED)

    def _probe(self, request: dict[str, Any]) -> None:
        path = Path(request["path"])
        try:
            self.channel.send("probed", path=str(path), **probe(path))
        except Exception as exc:
            self.channel.send("probe_failed", path=str(path), **_describe(exc))

    def _process(self, request: dict[str, Any]) -> None:
        from app.workers.pipeline import DocumentJob

        identity = request.get("id")

        def report(event: str, **data: Any) -> None:
            self.channel.send(event, id=identity, **data)

        report("started")
        try:
            options = OcrOptions.from_dict(request["options"])
            self.job = DocumentJob(Path(request["path"]), options, self.layout, report, self.token)
            result = self.job.run()
            report("finished", result=result.to_dict())
        except errors.Cancelled:
            report("cancelled")
        except Exception as exc:
            log.error("Could not process %s", request.get("path"), exc_info=True)
            report("failed", **_describe(exc))
        finally:
            self.job = None


def _describe(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, errors.OcrStudioError):
        return {"code": exc.code, "params": exc.params, "detail": exc.detail}
    if isinstance(exc, MemoryError):
        return {"code": "error.memory", "params": {}, "detail": ""}
    return {"code": "error.unexpected", "params": {}, "detail": f"{type(exc).__name__}: {exc}"}
