"""Interface text in Bengali and English."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from app.core.bengali import to_bengali_digits
from app.paths import resources_dir

LANGUAGES = {"bn": "বাংলা", "en": "English"}


@lru_cache(maxsize=4)
def _messages(language: str) -> dict[str, str]:
    path = resources_dir() / "i18n" / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8"))


class Translator:
    """Look up messages; numbers follow the language's digits."""

    def __init__(self, language: str = "bn") -> None:
        self.language = language if language in LANGUAGES else "en"

    def number(self, value: Any) -> str:
        return to_bengali_digits(value) if self.language == "bn" else str(value)

    def __call__(self, key: str, **params: Any) -> str:
        messages = _messages(self.language)
        text = messages.get(key) or _messages("en").get(key)
        if text is None:
            return key
        if 1 in (params.get("count"), params.get("done"), params.get("pages")):
            text = messages.get(f"{key}.one", text)
        numeric = {"pages", "page", "total", "done", "count", "value", "left", "errors", "kept", "read", "warnings"}
        values = {k: self.number(v) if k in numeric else v for k, v in params.items()}
        try:
            return text.format(**values)
        except (KeyError, IndexError):
            return text
