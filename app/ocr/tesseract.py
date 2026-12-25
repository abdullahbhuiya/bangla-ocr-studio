"""Run and describe the bundled Tesseract. The user's PATH is never consulted."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.core.workspace import plain_copy
from app.paths import IS_WINDOWS, Layout

CREATE_NO_WINDOW = 0x08000000


class TesseractMissing(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class TesseractInfo:
    path: Path
    version: str
    languages: tuple[str, ...]


def environment(layout: Layout) -> dict[str, str]:
    """Environment for Tesseract, with only our folders and Windows on PATH."""
    env = dict(os.environ)
    env["TESSDATA_PREFIX"] = str(plain_copy(layout.tessdata_dir, layout))
    # Pages are read in parallel instead. Several threads for one page wait for
    # each other in a busy loop, which stalls when other programs use the CPU.
    env["OMP_THREAD_LIMIT"] = "1"
    folders = [str(layout.tesseract_dir)]
    if IS_WINDOWS:
        root = os.environ.get("SystemRoot", r"C:\Windows")
        folders += [os.path.join(root, "System32"), root]
    else:
        folders += ["/usr/bin", "/bin"]
    env["PATH"] = os.pathsep.join(folders)
    return env


def run(layout: Layout, args: list[str], *, timeout: float = 60) -> subprocess.CompletedProcess[bytes]:
    exe = layout.tesseract_exe
    if not exe.exists():
        raise TesseractMissing(f"Tesseract was not found at {exe}")
    return subprocess.run(
        [str(exe), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env=environment(layout),
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW if IS_WINDOWS else 0,
        check=False,
    )


def installed_languages(layout: Layout) -> tuple[str, ...]:
    """Languages with a model on disk, without starting Tesseract."""
    if not layout.tessdata_dir.is_dir():
        return ()
    return tuple(sorted(p.stem for p in layout.tessdata_dir.glob("*.traineddata") if p.stat().st_size > 1000))


def version(layout: Layout) -> str:
    result = run(layout, ["--version"])
    text = (result.stdout or result.stderr).decode("utf-8", "replace")
    match = re.search(r"tesseract\s+v?(\S+)", text)
    if result.returncode != 0 or not match:
        detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise TesseractMissing(f"Tesseract did not start (code {result.returncode}). {detail}".strip())
    return match.group(1)


def describe(layout: Layout) -> TesseractInfo:
    """Start Tesseract and ask it for its version and languages."""
    found = version(layout)
    listing = run(layout, ["--list-langs"])
    lines = listing.stdout.decode("utf-8", "replace").splitlines()[1:]
    languages = tuple(sorted(line.strip() for line in lines if line.strip()))
    return TesseractInfo(layout.tesseract_exe, found, languages)
