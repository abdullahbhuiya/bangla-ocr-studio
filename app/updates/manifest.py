"""Read and check ``updates.json``, the publisher's list of approved releases."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from app.updates.components import is_known
from app.updates.errors import ManifestExpired, ManifestInvalid

SCHEMA_VERSION = 1
PRODUCT = "bangla-ocr-studio"
CHANNELS = ("stable", "beta")
MAX_MANIFEST_BYTES = 2_000_000
MAX_DOWNLOAD = 2 * 2**30
MAX_UNPACKED = 6 * 2**30
CLOCK_TOLERANCE = timedelta(days=1)
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class Release:
    component: str
    version: Version
    channel: str
    url: str
    size: int
    unpacked_size: int
    sha256: str
    architecture: str
    released: str = ""
    display_version: str = ""
    python_abi: str = ""
    min_app_version: str = ""
    requires: dict[str, SpecifierSet] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)
    license: str = ""
    details: dict[str, str] = field(default_factory=dict)

    @property
    def shown_version(self) -> str:
        return self.display_version or str(self.version)

    def note(self, language: str) -> str:
        return self.notes.get(language) or self.notes.get("en") or next(iter(self.notes.values()), "")


@dataclass(frozen=True, slots=True)
class Manifest:
    number: int  # rises with every publication
    issued: datetime
    expires: datetime
    app_version: str
    releases: tuple[Release, ...]


def _fail(message: str) -> ManifestInvalid:
    return ManifestInvalid(message)


def _text(data: dict[str, Any], key: str, *, required: bool = True, limit: int = 300) -> str:
    value = data.get(key, "" if not required else None)
    if not isinstance(value, str) or (required and not value) or len(value) > limit:
        raise _fail(f"'{key}' is missing or not valid")
    return value


def _count(data: dict[str, Any], key: str, limit: int) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or not 0 < value <= limit:
        raise _fail(f"'{key}' is missing or out of range")
    return value


def _time(data: dict[str, Any], key: str) -> datetime:
    try:
        value = datetime.fromisoformat(_text(data, key))
    except ValueError as exc:
        raise _fail(f"'{key}' is not a date") from exc
    if value.tzinfo is None:
        raise _fail(f"'{key}' has no time zone")
    return value.astimezone(UTC)


def _texts(data: dict[str, Any], key: str, limit: int) -> dict[str, str]:
    value = data.get(key, {})
    if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
        raise _fail(f"'{key}' is not valid")
    return {k[:60]: v[:limit] for k, v in list(value.items())[:60]}


def parse_requires(value: Any) -> dict[str, SpecifierSet]:
    if not isinstance(value, dict):
        raise _fail("'requires' is not valid")
    result = {}
    for name, rule in value.items():
        if not is_known(str(name)) or not isinstance(rule, str):
            raise _fail(f"'requires' names an unknown component: {name}")
        try:
            result[str(name)] = SpecifierSet(rule)
        except InvalidSpecifier as exc:
            raise _fail(f"'{rule}' is not a version rule") from exc
    return result


def _release(data: Any) -> Release:
    if not isinstance(data, dict):
        raise _fail("a release is not an object")
    component = _text(data, "component", limit=40)
    if not is_known(component):
        raise _fail(f"unknown component '{component}'")
    try:
        version = Version(_text(data, "version", limit=60))
        minimum = _text(data, "min_app_version", required=False, limit=60)
        if minimum:
            Version(minimum)
    except InvalidVersion as exc:
        raise _fail(str(exc)) from exc
    channel = _text(data, "channel")
    if channel not in CHANNELS:
        raise _fail(f"unknown channel '{channel}'")
    url = _text(data, "url", limit=2000)
    address = urlsplit(url)
    if address.scheme != "https" or not address.hostname or address.username:
        raise _fail("download addresses must use HTTPS")
    checksum = _text(data, "sha256").lower()
    if not _SHA256.fullmatch(checksum):
        raise _fail("'sha256' is not a SHA-256 checksum")
    return Release(
        component=component,
        version=version,
        channel=channel,
        url=url,
        size=_count(data, "size", MAX_DOWNLOAD),
        unpacked_size=_count(data, "unpacked_size", MAX_UNPACKED),
        sha256=checksum,
        architecture=_text(data, "architecture"),
        released=_text(data, "released", required=False),
        display_version=_text(data, "display_version", required=False),
        python_abi=_text(data, "python_abi", required=False),
        min_app_version=minimum,
        requires=parse_requires(data.get("requires", {})),
        notes=_texts(data, "notes", 4000),
        license=_text(data, "license", required=False),
        details=_texts(data, "details", 200),
    )


def parse_manifest(raw: bytes, *, now: datetime | None = None) -> Manifest:
    """Validate a manifest whose signature has already been verified."""
    if len(raw) > MAX_MANIFEST_BYTES:
        raise _fail("the manifest is too large")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise _fail(f"not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("product") != PRODUCT:
        raise _fail("this manifest belongs to another product")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise _fail(f"manifest format {data.get('schema_version')} is not supported by this version")

    now = now or datetime.now(UTC)
    issued, expires = _time(data, "issued_at"), _time(data, "expires_at")
    if issued > now + CLOCK_TOLERANCE:
        raise _fail("the manifest is dated in the future; check this computer's clock")
    if expires <= now:
        raise ManifestExpired(f"valid until {expires:%Y-%m-%d}")
    entries = data.get("releases")
    if not isinstance(entries, list) or len(entries) > 500:
        raise _fail("'releases' is not valid")
    releases = tuple(_release(entry) for entry in entries)
    names = [(r.component, r.version) for r in releases]
    if len(set(names)) != len(names):
        raise _fail("a release is listed twice")
    return Manifest(
        number=_count(data, "manifest_version", 2**53),
        issued=issued,
        expires=expires,
        app_version=_text(data, "app_version", limit=60),
        releases=releases,
    )
