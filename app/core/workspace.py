"""Temporary folders of the OCR processes.

Every process has a folder of its own, named after its process id.

Tesseract cannot open a path with Bengali letters, not even through the short
name that Windows keeps for it. For accounts such as C:\\Users\\রহিম the folder
is therefore in C:\\ProgramData, closed to other users, and the models are
linked into it.
"""

from __future__ import annotations

import logging
import os
import shutil
from functools import cache
from pathlib import Path

from app.core.processes import is_running
from app.paths import IS_WINDOWS, Layout, is_ascii
from app.version import APP_ID

log = logging.getLogger("app.workspace")


def _public() -> Path:
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / APP_ID


def _places(layout: Layout) -> list[Path]:
    return [layout.work_dir, _public()] if IS_WINDOWS else [layout.work_dir]


def work_root(layout: Layout) -> Path:
    """This process's temporary folder, at a path that every native tool can open."""
    name = f"{os.getpid()}-work"
    if IS_WINDOWS and not is_ascii(layout.work_dir):
        try:
            _public().mkdir(parents=True, exist_ok=True)
            (_public() / name).mkdir(mode=0o700, exist_ok=True)  # for this user only
            return _public() / name
        except OSError:
            log.warning("No temporary folder in %s", _public(), exc_info=True)
    own = layout.work_dir / name
    own.mkdir(parents=True, exist_ok=True)
    return own


def clear_work(layout: Layout) -> None:
    """Delete temporary files of processes that are no longer running."""
    for place in _places(layout):
        for entry in place.iterdir() if place.is_dir() else ():
            owner = entry.name.split("-", 1)[0]
            if not (owner.isdigit() and is_running(int(owner))):
                shutil.rmtree(entry, ignore_errors=True)


def remove_work(layout: Layout, pid: int) -> None:
    """Delete the temporary files of a process that has just ended."""
    if pid and not is_running(pid):
        for place in _places(layout):
            shutil.rmtree(place / f"{pid}-work", ignore_errors=True)


@cache
def plain_copy(folder: Path, layout: Layout) -> Path:
    """The same files in a folder that Tesseract can open. On the same drive this takes no space."""
    if not IS_WINDOWS or is_ascii(folder):
        return folder
    target = work_root(layout) / folder.name
    shutil.rmtree(target, ignore_errors=True)
    try:
        for source in folder.rglob("*"):
            if source.is_file():
                copy = target / source.relative_to(folder)
                copy.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(source, copy)
                except OSError:  # another drive, or a file system without links
                    shutil.copyfile(source, copy)
    except OSError:
        log.warning("%s could not be linked", folder, exc_info=True)
        return folder
    return target
