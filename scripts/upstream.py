"""Ask the official sources which versions exist. Nothing is changed here.

GitHub's answers include a SHA-256 checksum for every release file, and PyPI's
for every package. A file whose checksum differs is refused.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from packaging.tags import Tag, compatible_tags, cpython_tags
from packaging.utils import parse_wheel_filename
from packaging.version import InvalidVersion, Version

GITHUB = "https://github.com"
API = "https://api.github.com/repos"
RAW = "https://raw.githubusercontent.com"
_ABI = (3, 12)


@dataclass(frozen=True, slots=True)
class Found:
    """A new version of a file that does not come from PyPI."""

    source: dict[str, str]  # new row for sources.json
    size: int
    sha256: str
    old: str
    new: str


def get(url: str) -> bytes:
    headers = {"User-Agent": "bangla-ocr-studio-updates"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith(API):
        headers["Authorization"] = f"Bearer {token}"
    for attempt in range(9):  # about four minutes, because nobody is there to try again
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code < 500 and exc.code != 429 or attempt == 8:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 8:
                raise
        time.sleep(min(60, 2**attempt * 3))
    raise AssertionError


def get_json(url: str) -> Any:
    return json.loads(get(url))


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _releases(repository: str) -> list[dict[str, Any]]:
    found = get_json(f"{API}/{repository}/releases?per_page=30")
    return [release for release in found if not release["draft"] and not release["prerelease"]]


def _asset(repository: str, pattern: str, newest: datetime) -> list[tuple[Version, dict[str, Any]]]:
    """Release files that match a pattern and are old enough, newest version first."""
    files = []
    for release in _releases(repository):
        if _time(release["published_at"]) > newest:
            continue
        for asset in release["assets"]:
            match = re.fullmatch(pattern, asset["name"])
            if match:
                files.append((Version(match.group(1)), asset))
    return sorted(files, key=lambda item: item[0], reverse=True)


def _checked(asset: dict[str, Any]) -> tuple[int, str]:
    """Download a release file and compare it with GitHub's checksum."""
    data = get(asset["browser_download_url"])
    checksum = hashlib.sha256(data).hexdigest()
    published = asset.get("digest") or ""
    if published != f"sha256:{checksum}" or len(data) != asset["size"]:
        raise RuntimeError(f"{asset['name']} does not match the checksum on GitHub")
    return len(data), checksum


def release_file(row: dict[str, str], repository: str, pattern: str, newest: datetime, below: str) -> tuple[Found | None, str]:
    """The newest allowed release file, and the newest version that is not allowed."""
    current, limit = Version(row["version"]), Version(below)
    offered = _asset(repository, pattern, newest)
    beyond = next((str(version) for version, _ in offered if version >= limit), "")
    for version, asset in offered:
        if current < version < limit:
            size, checksum = _checked(asset)
            new = {
                **row, "version": str(version), "url": asset["browser_download_url"],
                "verified_against": "SHA-256 checksum that GitHub publishes for this release file",
            }  # fmt: skip
            return Found(new, size, checksum, row["version"], str(version)), beyond
    return None, beyond


def tesseract(row: dict[str, str], newest: datetime, below: str) -> tuple[Found | None, str]:
    return release_file(row, "tesseract-ocr/tesseract", r"tesseract-ocr-w64-setup-([\d.]+)\.exe", newest, below)


def font(row: dict[str, str], newest: datetime, below: str) -> tuple[Found | None, str]:
    return release_file(row, "notofonts/bengali", r"NotoSansBengali-v([\d.]+)\.zip", newest, below)


def model(row: dict[str, str], newest: datetime) -> Found | None:
    """A language model is a plain file in a repository, so its last change counts."""
    repository, code = "tesseract-ocr/tessdata_best", row["id"].removeprefix("tessdata-")
    commit = re.search(r"/([0-9a-f]{40})/", row["url"]).group(1)  # type: ignore[union-attr]
    known = get_json(f"{API}/{repository}/commits?path={code}.traineddata&sha={commit}&per_page=1")[0]["sha"]
    until = newest.strftime("%Y-%m-%dT%H:%M:%SZ")
    last = get_json(f"{API}/{repository}/commits?path={code}.traineddata&until={until}&per_page=1")[0]
    if last["sha"] == known:
        return None
    url = f"{RAW}/{repository}/{last['sha']}/{code}.traineddata"
    data = get(url)
    changed = _time(last["commit"]["committer"]["date"])
    base = ".".join(row["version"].split(".")[:3])
    version = f"{base}.{changed:%Y%m%d}"
    new = {**row, "version": version, "url": url, "verified_against": "contents of the commit named in the address"}
    return Found(new, len(data), hashlib.sha256(data).hexdigest(), row["version"], version)


def tags(repository: str) -> list[str]:
    command = ["git", "ls-remote", "--tags", "--refs", f"{GITHUB}/{repository}"]
    listing = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    return re.findall(r"refs/tags/(\S+)$", listing, re.MULTILINE)


def python(row: dict[str, str], newest: datetime, below: str) -> Found | None:
    """The newest Python 3.12 of the project that also makes uv's Python builds.

    It publishes several times a month and names its releases after the day, so
    this takes the last one that is old enough.
    """
    repository = "astral-sh/python-build-standalone"
    days = sorted((tag for tag in tags(repository) if re.fullmatch(r"20\d{6}", tag)), reverse=True)
    day = next((tag for tag in days if datetime.strptime(tag, "%Y%m%d").replace(tzinfo=newest.tzinfo) <= newest), "")
    if day <= row["version"].split("+")[1]:
        return None
    files = f"{GITHUB}/{repository}/releases/download/{day}"
    pattern = r"^([0-9a-f]{64})\s+\*?(cpython-(3\.\d+\.\d+)\+(\d+)-x86_64-pc-windows-msvc-install_only\.tar\.gz)$"
    sums = get(f"{files}/SHA256SUMS").decode()
    current = Version(row["version"].split("+")[0])
    offered = [(Version(m[2]), m) for m in re.findall(pattern, sums, re.MULTILINE) if current < Version(m[2]) < Version(below)]
    if not offered:
        return None
    version, (checksum, name, number, build) = max(offered)
    url = f"{files}/{name.replace('+', '%2B')}"
    data = get(url)
    if hashlib.sha256(data).hexdigest() != checksum:
        raise RuntimeError(f"{name} does not match SHA256SUMS")
    new = {**row, "version": f"{number}+{build}", "url": url, "verified_against": "SHA256SUMS published with the release"}
    return Found(new, len(data), checksum, str(current), str(version))


# -- PyPI -------------------------------------------------------------------


def _tags() -> list[Tag]:
    """What a 64-bit Windows Python 3.12 can install, best first."""
    platforms = ["win_amd64"]
    return [*cpython_tags(_ABI, ["cp312"], platforms), *compatible_tags(_ABI, "cp312", platforms)]


def pypi(name: str, version: str | None = None) -> dict[str, Any]:
    return get_json(f"https://pypi.org/pypi/{name}/{f'{version}/' if version else ''}json")


def pypi_entry(name: str, version: str, block: str, component: str) -> dict[str, Any]:
    """The vendor-lock.json row of a package, for the wheel that pip would choose."""
    published = pypi(name, version)
    order = {tag: position for position, tag in enumerate(_tags())}
    wheels = []
    for item in published["urls"]:
        if item["packagetype"] == "bdist_wheel" and not item.get("yanked"):
            fitting = [order[tag] for tag in parse_wheel_filename(item["filename"])[3] if tag in order]
            if fitting:
                wheels.append((min(fitting), item["filename"], item))
    if not wheels:
        raise RuntimeError(f"{name} {version} has no wheel for 64-bit Windows and Python 3.12")
    item = min(wheels)[2]
    checksum = item["digests"]["sha256"]
    if checksum not in block:
        raise RuntimeError(f"{item['filename']} does not match requirements.lock")
    info = published["info"]
    return {
        "id": f"pypi-{name}", "name": name, "version": version, "file": item["filename"], "url": item["url"],
        "size": item["size"], "sha256": checksum,
        "license": info.get("license_expression") or (info.get("license") or "see wheel").splitlines()[0][:80],
        "homepage": f"https://pypi.org/project/{name}/{version}/",
        "verified_against": "PyPI and requirements.lock", "component": component,
    }  # fmt: skip


def newer_than_allowed(name: str, below: str, newest: datetime) -> str:
    """The newest final version at or above the limit, if there is one."""
    versions = []
    for text, files in pypi(name)["releases"].items():
        try:
            version = Version(text)
        except InvalidVersion:
            continue
        old_enough = files and min(_time(item["upload_time_iso_8601"]) for item in files) <= newest
        if version >= Version(below) and not version.is_prerelease and old_enough:
            versions.append(version)
    return str(max(versions)) if versions else ""


def cutoff(now: datetime, wait_days: int) -> datetime:
    return now - timedelta(days=wait_days)
