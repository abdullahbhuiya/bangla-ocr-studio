"""One ZIP with everything needed to understand a problem."""

from __future__ import annotations

import json
import os
import platform
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from app.paths import Layout, system_name
from app.version import APP_VERSION


def system_information(layout: Layout) -> dict[str, Any]:
    return {
        "created": datetime.now().isoformat(timespec="seconds"),
        "application": APP_VERSION,
        "system": system_name(),
        "machine": platform.machine(),
        "processors": os.cpu_count(),
        "python": sys.version,
        "frozen": bool(getattr(sys, "frozen", False)),
        "portable": layout.portable,
        "program_folder": str(layout.app_dir),
        "data_folder": str(layout.data_dir),
    }


def export_diagnostics(layout: Layout, target: Path, health: dict[str, Any] | None = None) -> None:
    """Collect logs, settings and versions. Documents and their text are not included."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("system.json", json.dumps(system_information(layout), ensure_ascii=False, indent=2))
        if health:
            package.writestr("health.json", json.dumps(health, ensure_ascii=False, indent=2))
        for path in (layout.settings_file, layout.registry_file, layout.updates_dir / "last-result.json"):
            if path.is_file():
                package.write(path, path.name)
        if layout.logs_dir.is_dir():
            for path in sorted(layout.logs_dir.glob("*.log*")):
                package.write(path, f"logs/{path.name}")
        for journal in layout.updates_dir.glob("staging/*/transaction.json"):
            package.write(journal, f"updates/{journal.parent.name}.json")
