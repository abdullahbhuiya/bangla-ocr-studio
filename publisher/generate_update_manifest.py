"""Create updates.json from the packages in a release folder.

    python publisher/generate_update_manifest.py release \\
        --base-url https://github.com/OWNER/REPO/releases/download/v1.0.1/ --previous previous/updates.json

``--previous`` carries over older packages that are still offered and raises
the manifest number. Programs reject any manifest with a lower number.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urljoin

from _common import stop
from packaging.version import Version

from app.updates.archive import file_digest
from app.updates.manifest import PRODUCT, SCHEMA_VERSION, parse_manifest
from app.version import APP_VERSION, PLATFORM_TAG


def _newest(releases: list[dict], component: str, channels: tuple[str, ...]) -> str:
    versions = [Version(r["version"]) for r in releases if r["component"] == component and r["channel"] in channels]
    return str(max(versions)) if versions else ""


def build_manifest(folder: Path, base_url: str, previous: dict | None, valid_days: int, keep: int = 2) -> dict:
    releases = []
    for description in sorted(folder.glob("*.json")):
        data = json.loads(description.read_text(encoding="utf-8"))
        if "component" not in data or "file" not in data:
            continue
        archive = folder / data.pop("file")
        if not archive.is_file() or archive.stat().st_size != data["size"] or file_digest(archive) != data["sha256"]:
            stop(f"{archive.name} does not match its description; package it again")
        data["url"] = urljoin(base_url, quote(archive.name))
        releases.append(data)
    if not releases and previous is None:
        stop(f"no packages found in {folder}")

    for old in (previous or {}).get("releases", []):
        same = [r for r in releases if (r["component"], r["version"]) == (old["component"], old["version"])]
        if same and same[0]["sha256"] != old["sha256"]:
            stop(f"{old['component']} {old['version']} was already published with other contents; raise the version")
        if not same:
            releases.append(old)
    order = {"stable": 0, "beta": 1}
    releases.sort(key=lambda r: (r["component"], order[r["channel"]], Version(r["version"])))
    trimmed = []
    for release in releases:  # older versions stay available for programs that cannot take the newest
        newer = [
            r for r in releases
            if (r["component"], r["channel"]) == (release["component"], release["channel"])
            and Version(r["version"]) > Version(release["version"])
        ]  # fmt: skip
        if len(newer) < keep:
            trimmed.append(release)

    now = datetime.now(UTC).replace(microsecond=0)
    return {
        "schema_version": SCHEMA_VERSION,
        "product": PRODUCT,
        "manifest_version": (previous or {}).get("manifest_version", 0) + 1,
        "issued_at": now.isoformat(),
        "expires_at": (now + timedelta(days=valid_days)).isoformat(),
        "app_version": _newest(trimmed, "app", ("stable",)) or (previous or {}).get("app_version") or APP_VERSION,
        "architecture": PLATFORM_TAG,
        "channels": {"stable": "for everyone", "beta": "for testers"},
        "releases": trimmed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path, help="folder made by package_component.py")
    parser.add_argument("--base-url", required=True, help="HTTPS folder where the packages will be downloadable")
    parser.add_argument("--previous", type=Path, help="the updates.json that is published now")
    parser.add_argument("--output", type=Path, help="default: updates.json in the release folder")
    parser.add_argument("--valid-days", type=int, default=365, help="programs reject the manifest afterwards")
    arguments = parser.parse_args()
    if not arguments.base_url.startswith("https://"):
        stop("--base-url must use HTTPS")
    if not 1 <= arguments.valid_days <= 800:
        stop("--valid-days must be between 1 and 800")
    previous = json.loads(arguments.previous.read_text(encoding="utf-8")) if arguments.previous else None
    base_url = arguments.base_url if arguments.base_url.endswith("/") else arguments.base_url + "/"
    manifest = build_manifest(arguments.folder, base_url, previous, arguments.valid_days)
    raw = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    parse_manifest(raw)  # the same checks the program makes
    output = arguments.output or arguments.folder / "updates.json"
    output.write_bytes(raw)
    print(f"{output}: manifest {manifest['manifest_version']}, {len(manifest['releases'])} releases,")
    print(f"valid until {manifest['expires_at'][:10]}. Sign it next with sign_update_manifest.py.")


if __name__ == "__main__":
    main()
