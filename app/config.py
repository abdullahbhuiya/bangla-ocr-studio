"""Publisher settings from ``app_config.json`` beside the program."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, fields

from app.paths import Layout

log = logging.getLogger("app")


@dataclass(frozen=True, slots=True)
class AppConfig:
    update_manifest_url: str = ""
    source_code_url: str = ""
    website_url: str = ""


def load_config(layout: Layout) -> AppConfig:
    try:
        data = json.loads(layout.app_config_file.read_text(encoding="utf-8"))
        known = {f.name for f in fields(AppConfig)}
        return AppConfig(**{k: str(v) for k, v in data.items() if k in known})
    except FileNotFoundError:
        return AppConfig()
    except (OSError, ValueError, AttributeError):
        log.warning("app_config.json could not be read", exc_info=True)
        return AppConfig()
