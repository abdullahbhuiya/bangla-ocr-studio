"""``component-registry.json``: what is installed, and what it needs."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packaging.specifiers import SpecifierSet
from packaging.version import Version

from app.updates.errors import InstallFailed
from app.updates.manifest import Release, parse_requires


@dataclass(frozen=True, slots=True)
class Installed:
    component: str
    version: Version
    display_version: str = ""
    installed_at: str = ""
    requires: dict[str, SpecifierSet] = field(default_factory=dict)
    details: dict[str, str] = field(default_factory=dict)

    @property
    def shown_version(self) -> str:
        return self.display_version or str(self.version)


@dataclass(frozen=True, slots=True)
class Registry:
    architecture: str
    python_abi: str
    components: dict[str, Installed]


def write_json(path: Path, data: Any) -> None:
    """Replace a file in one step, so a power cut leaves the old or the new one."""
    temporary = path.with_name(path.name + ".new")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def load_raw(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["schema"] != 1 or not isinstance(data["components"], dict):
            raise ValueError("unknown format")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise InstallFailed(f"The list of installed components cannot be read: {exc}") from exc
    return data


def load(path: Path) -> Registry:
    data = load_raw(path)
    components = {
        name: Installed(
            component=name,
            version=Version(entry["version"]),
            display_version=entry.get("display_version", ""),
            installed_at=entry.get("installed_at", ""),
            requires=parse_requires(entry.get("requires", {})),
            details=dict(entry.get("details", {})),
        )
        for name, entry in data["components"].items()
    }
    return Registry(data["architecture"], data["python_abi"], components)


def entry_for(release: Release, installed_at: str) -> dict[str, Any]:
    """Registry record for a release that has just been installed."""
    return {
        "version": str(release.version),
        "display_version": release.display_version,
        "installed_at": installed_at,
        "requires": {name: str(rule) for name, rule in release.requires.items()},
        "details": release.details,
    }
