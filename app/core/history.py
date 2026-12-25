"""A list of processed documents, newest last."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from app.core.jobs import DocumentResult

log = logging.getLogger("app.history")
KEEP = 500


class History:
    def __init__(self, path: Path) -> None:
        self.path = path

    def add(self, result: DocumentResult) -> None:
        entry = {"time": datetime.now().isoformat(timespec="seconds"), **result.to_dict()}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            log.warning("The history could not be written", exc_info=True)

    def entries(self) -> list[dict[str, Any]]:
        """Newest first."""
        found = []
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        for line in lines[-KEEP:]:
            try:
                entry = json.loads(line)
                found.append({"outputs": {}, "source": "", "time": "", "pages": 0, **entry})
            except (ValueError, TypeError):
                continue
        return found[::-1]

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)
