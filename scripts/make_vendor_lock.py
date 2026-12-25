"""Write vendor-lock.json: every file a build needs, where it comes from, and its checksum.

Run this only when a dependency changes on purpose. Builds and
download_dependencies.ps1 read the result and never look for newer versions.

    python scripts/make_vendor_lock.py --downloads vendor/downloads

sources.json names the files that do not come from PyPI, requirements.lock the
packages that do.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.config import LOCK, REQUIREMENTS, SOURCES, block_version, lock_blocks, package_groups
from scripts.upstream import pypi_entry


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def file_name(url: str) -> str:
    return urllib.request.url2pathname(url.rsplit("/", 1)[1]).replace("%2B", "+")


def components_of(lock: str) -> dict[str, str]:
    """Package name -> the parts of the program that contain it."""
    used: dict[str, list[str]] = {}
    for part, names in package_groups(lock).items():
        for name in names:
            used.setdefault(name, []).append(part)
    return {name: ", ".join(parts) for name, parts in used.items()}


def source_entry(source: dict[str, str], size: int, checksum: str) -> dict[str, object]:
    return {
        "id": source["id"], "name": source["name"], "version": source["version"], "file": file_name(source["url"]),
        "url": source["url"], "size": size, "sha256": checksum, "license": source["license"],
        "homepage": source["homepage"], "verified_against": source["verified_against"],
    }  # fmt: skip


def write(entries: list[dict[str, object]]) -> None:
    data = {"schema": 1, "written": date.today().isoformat(), "files": entries}
    LOCK.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--downloads", type=Path, required=True)
    downloads = parser.parse_args().downloads
    entries = []
    for source in json.loads(SOURCES.read_text(encoding="utf-8")):
        path = downloads / file_name(source["url"])
        if not path.exists():
            raise SystemExit(f"{path} is missing; download it from {source['url']}")
        entries.append(source_entry(source, path.stat().st_size, digest(path)))

    lock = REQUIREMENTS.read_text(encoding="utf-8")
    used = components_of(lock)
    for name, block in lock_blocks(lock).items():
        entry = pypi_entry(name, block_version(block), block, used[name])
        path = downloads / entry["file"]
        if path.exists() and digest(path) != entry["sha256"]:
            raise SystemExit(f"{path.name} does not match PyPI")
        entries.append(entry)
    write(entries)
    print(f"{LOCK.name}: {len(entries)} files, {sum(e['size'] for e in entries) / 2**20:.0f} MB")


if __name__ == "__main__":
    main()
