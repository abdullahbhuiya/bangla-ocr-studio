"""Pack parts of a finished build as update packages.

    python publisher/package_component.py --build dist/BanglaOCRStudio --component tesseract --output release \\
        --notes-en "Faster recognition." --notes-bn "শনাক্তকরণ দ্রুততর হয়েছে।"

Versions and compatibility rules come from the build's component registry.
Each package gets a small .json file, which generate_update_manifest.py reads.
"""

from __future__ import annotations

import argparse
import json
import zipfile
from datetime import date
from pathlib import Path

from _common import stop

from app.updates.archive import checked_name, file_digest
from app.updates.components import component, is_known
from app.version import PLATFORM_TAG, PYTHON_ABI

LICENSES = {
    "app": "AGPL-3.0-or-later",
    "tesseract": "Apache-2.0 and others",
    "ocr-pipeline": "MPL-2.0 and others",
    "pdf-engine": "AGPL-3.0-only, Apache-2.0, BSD-3-Clause",
    "fonts": "OFL-1.1",
}
_FIXED_TIME = (2026, 1, 1, 0, 0, 0)  # equal contents give an equal checksum


def pack(build: Path, component_id: str, target: Path) -> int:
    """Write the archive and return its unpacked size."""
    files = []
    for root in component(component_id).paths:
        path = build / root
        if path.is_dir():
            files += [item for item in path.rglob("*") if item.is_file()]
        elif path.is_file():
            files.append(path)
    if not files:
        stop(f"the build contains no files for {component_id}")
    total = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as package:
        for path in sorted(files, key=lambda p: p.relative_to(build).as_posix()):
            name = checked_name(path.relative_to(build).as_posix(), component_id)
            entry = zipfile.ZipInfo(name, _FIXED_TIME)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            package.writestr(entry, path.read_bytes())
            total += path.stat().st_size
    return total


def describe(
    component_id: str, entry: dict, archive: Path, unpacked: int, notes: dict[str, str], channel: str = "stable"
) -> dict:
    """What updates.json says about a package. ``entry`` comes from a component registry."""
    portable = component_id == "fonts" or component_id.startswith("model-")
    return {
        "component": component_id,
        "version": entry["version"],
        "display_version": entry.get("display_version", ""),
        "channel": channel,
        "architecture": "any" if portable else PLATFORM_TAG,
        "python_abi": PYTHON_ABI if component_id in ("ocr-pipeline", "pdf-engine") else "",
        "released": date.today().isoformat(),
        "file": archive.name,
        "size": archive.stat().st_size,
        "unpacked_size": unpacked,
        "sha256": file_digest(archive),
        "requires": entry.get("requires", {}),
        "details": entry.get("details", {}),
        "license": LICENSES.get(component_id, "Apache-2.0"),
        "notes": {language: text for language, text in notes.items() if text},
    }


def package_name(component_id: str, version: str) -> str:
    return f"{component_id}-{version}-{PLATFORM_TAG}"


def package(build: Path, component_id: str, output: Path, notes: dict[str, str], channel: str = "stable") -> Path:
    if not is_known(component_id):
        stop(f"unknown component {component_id}")
    registry = json.loads((build / "component-registry.json").read_text(encoding="utf-8"))
    entry = registry["components"].get(component_id)
    if entry is None:
        stop(f"{component_id} is not in the build's component registry")
    output.mkdir(parents=True, exist_ok=True)
    name = package_name(component_id, entry["version"])
    archive = output / f"{name}.zip"
    details = describe(component_id, entry, archive, pack(build, component_id, archive), notes, channel)
    description = output / f"{name}.json"
    description.write_text(json.dumps(details, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{archive.name}  {details['size']:,} bytes  {details['sha256']}")
    return description


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--build", type=Path, required=True, help="the finished program folder")
    parser.add_argument("--component", action="append", required=True, help="repeat for several, or use 'all'")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--channel", choices=("stable", "beta"), default="stable")
    parser.add_argument("--notes-en", default="")
    parser.add_argument("--notes-bn", default="")
    arguments = parser.parse_args()
    names = arguments.component
    if names == ["all"]:
        names = list(json.loads((arguments.build / "component-registry.json").read_text(encoding="utf-8"))["components"])
    for name in names:
        package(
            arguments.build, name, arguments.output, {"en": arguments.notes_en, "bn": arguments.notes_bn},
            arguments.channel,
        )  # fmt: skip


if __name__ == "__main__":
    main()
