"""Unpack update packages without trusting anything inside them."""

from __future__ import annotations

import hashlib
import re
import stat
import zipfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from app.updates.components import component, owns
from app.updates.errors import NoSpace, UnsafeArchive

_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(?:\..*)?", re.IGNORECASE)
_BAD_CHARACTER = re.compile(r'[<>:"|?*\\\x00-\x1f]')
_MAX_FILES = 50_000
_CHUNK = 1 << 20


def checked_name(name: str, component_id: str) -> str:
    """Return a safe relative path, or raise ``UnsafeArchive``."""
    if not name or name.startswith("/") or _BAD_CHARACTER.search(name):
        raise UnsafeArchive(f"unsafe name {name!r}")
    parts = name.rstrip("/").split("/")
    for part in parts:
        if part in ("", ".", "..") or part.endswith((" ", ".")) or _DEVICE.fullmatch(part):
            raise UnsafeArchive(f"unsafe name {name!r}")
    path = "/".join(parts)
    if not owns(component_id, path):
        raise UnsafeArchive(f"{path!r} does not belong to {component_id}")
    return path


def unpack(
    archive: Path,
    target: Path,
    component_id: str,
    unpacked_size: int,
    progress: Callable[[int], None] = lambda done: None,
) -> None:
    """Extract an archive whose checksum has already been verified."""
    try:
        with zipfile.ZipFile(archive) as package:
            entries = package.infolist()
            if len(entries) > _MAX_FILES:
                raise UnsafeArchive("too many files")
            names, total = {}, 0
            for entry in entries:
                kind = stat.S_IFMT(entry.external_attr >> 16)
                if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise UnsafeArchive(f"{entry.filename!r} is not an ordinary file")
                if entry.flag_bits & 0x1:
                    raise UnsafeArchive("encrypted entries are not allowed")
                path = checked_name(entry.orig_filename, component_id)  # before Python tidies it
                if path.lower() in names:
                    raise UnsafeArchive(f"{path!r} appears twice")
                names[path.lower()] = path
                total += entry.file_size
            if total > unpacked_size:
                raise UnsafeArchive("larger than announced")
            _extract(package, entries, target, component_id, unpacked_size, progress)
    except zipfile.BadZipFile as exc:
        raise UnsafeArchive(f"not a valid package: {exc}") from exc
    except OSError as exc:
        if exc.errno == 28 or getattr(exc, "winerror", None) == 112:
            raise NoSpace() from exc
        raise
    missing = [root for root in component(component_id).paths if not (target / root).exists()]
    if len(missing) == len(component(component_id).paths):
        raise UnsafeArchive("the package is empty")


def _extract(
    package: zipfile.ZipFile,
    entries: list[zipfile.ZipInfo],
    target: Path,
    component_id: str,
    limit: int,
    progress: Callable[[int], None],
) -> None:
    written = 0
    for entry in entries:
        path = target.joinpath(*PurePosixPath(checked_name(entry.filename, component_id)).parts)
        if entry.is_dir():
            path.mkdir(parents=True, exist_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with package.open(entry) as source, path.open("xb") as output:
            while chunk := source.read(_CHUNK):
                written += len(chunk)
                if written > limit:  # headers can lie about sizes
                    raise UnsafeArchive("larger than announced")
                output.write(chunk)
                progress(written)


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def tree_digest(path: Path) -> str:
    """One checksum for a file, or for a folder and every file in it."""
    if path.is_file():
        return file_digest(path)
    digest = hashlib.sha256()
    for item in sorted(p for p in path.rglob("*") if p.is_file()):
        name = item.relative_to(path).as_posix()
        digest.update(f"{file_digest(item)}  {name}\n".encode())
    return digest.hexdigest()
