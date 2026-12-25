"""The weekly automatic update: finding, choosing, writing and publishing new versions."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging.version import Version

from app.updates.signing import key_id, public_bytes
from scripts import auto_report, auto_update, config, licenses, upstream

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2027, 2, 6, 3, 0, tzinfo=UTC)
POLICY = {
    "wait_days": 7, "quiet_days": 28, "hold": [], "below": {"tesseract": "6", "fonts": "4", "python": "3.13", "ocrmypdf": "18"},
}  # fmt: skip
LOCK_TEXT = config.REQUIREMENTS.read_text(encoding="utf-8")
# These tests also run after automatic updates, so they must not depend on today's versions.
APP, OCRMYPDF = auto_update.app_version(), config.locked_versions()["ocrmypdf"]
NEXT_APP = auto_update._next_patch(APP, APP)


def raise_versions(text: str, **versions: str) -> str:
    """A lock file in which some packages have other versions."""
    for name, version in versions.items():
        text = re.sub(rf"^{name.replace('_', '-')}==\S+", f"{name.replace('_', '-')}=={version}", text, flags=re.MULTILINE)
    return text


# -- groups --------------------------------------------------------------------


def test_every_package_belongs_to_a_part():
    groups = config.package_groups(LOCK_TEXT)
    assert {"ocrmypdf", "pikepdf", "pillow", "python-docx", "lxml"} <= set(groups["ocr-pipeline"])
    assert set(groups["pdf-engine"]) == {"pymupdf", "pypdfium2"}
    assert {"pyside6-essentials", "shiboken6", "cryptography", "cffi", "certifi"} <= set(groups["program"])
    assert {"pyinstaller", "pytest"} <= set(groups["build tools"])
    assert not set(groups["build tools"]) & {*groups["ocr-pipeline"], *groups["program"]}


def test_a_new_library_joins_the_part_that_needs_it():
    text = LOCK_TEXT.replace("# via ocrmypdf", "# via ocrmypdf", 1) + "newlib==1.0 \\\n    --hash=sha256:00\n    # via ocrmypdf\n"
    assert "newlib" in config.package_groups(text)["ocr-pipeline"]


def test_part_of_a_lock_file_is_taken_only_if_every_owner_agrees():
    new = raise_versions(LOCK_TEXT, ocrmypdf="17.16.0", pymupdf="1.29.0", cryptography="52.0.0", pytest="99")

    def chosen(*accepted: str) -> dict[str, str]:
        blocks = config.lock_blocks(auto_update.compose_lock(LOCK_TEXT, new, set(accepted)))
        return {name: config.block_version(block) for name, block in blocks.items()}

    old = {name: config.block_version(block) for name, block in config.lock_blocks(LOCK_TEXT).items()}
    assert chosen() == old
    assert chosen("pdf-engine") == {**old, "pymupdf": "1.29.0"}
    assert chosen("ocr-pipeline") == {**old, "ocrmypdf": "17.16.0"}  # cryptography is also part of the program
    both = chosen("ocr-pipeline", "program")
    assert both == {**old, "ocrmypdf": "17.16.0", "cryptography": "52.0.0"}
    assert chosen(*auto_update.LIBRARIES)["pytest"] == old["pytest"]  # tools are changed by hand


# -- version numbers -------------------------------------------------------------


def test_version_numbers_of_the_parts():
    after = auto_update._next
    assert after("17.15.1", "17.15.1", "17.16.0") == "17.16.0"
    assert after("17.15.1", "17.15.1", "17.15.1") == "17.15.1.1"
    assert after("17.15.1.1", "17.15.1.1", "17.15.1") == "17.15.1.2"
    assert after("17.15.1.2", "17.15.1.1", "17.15.1") == "17.15.1.2"  # not published yet
    day = NOW.date()
    assert auto_update._next_month("2026.12.1", "2026.12.1", day) == "2027.2.1"
    assert auto_update._next_month("2027.2.1", "2027.2.1", day) == "2027.2.2"
    assert auto_update._next_patch("1.0.0", "1.0.0") == "1.0.1"
    assert auto_update._next_patch("1.1.0", "1.0.4") == "1.1.0"
    order = ["17.15.1", "17.15.1.1", "17.15.1.2", "17.16.0"]
    assert sorted(order, key=Version) == order


# -- official sources --------------------------------------------------------------


@pytest.fixture
def github(monkeypatch):
    """A made-up GitHub. ``files`` maps addresses to contents."""
    files: dict[str, bytes] = {}
    monkeypatch.setattr(upstream, "get", lambda address: files[address])

    def release(repository: str, name: str, days: int, *, data: bytes = b"setup", digest: str | None = None, **more):
        listing = f"{upstream.API}/{repository}/releases?per_page=30"
        address = f"https://github.com/{repository}/{name}"
        files[address] = data
        asset = {
            "name": name, "size": len(data), "browser_download_url": address,
            "digest": digest or f"sha256:{hashlib.sha256(data).hexdigest()}",
        }  # fmt: skip
        made = (NOW - timedelta(days=days)).isoformat().replace("+00:00", "Z")
        known = json.loads(files.get(listing, b"[]"))
        files[listing] = json.dumps([*known, {"draft": False, "prerelease": False, "published_at": made, "assets": [asset], **more}]).encode()

    release.files = files
    return release


ROW = {
    "id": "tesseract", "name": "Tesseract", "version": "5.5.6.20261219", "license": "Apache-2.0", "homepage": "",
    "url": "https://github.com/old.exe", "verified_against": "",
}  # fmt: skip
NEWEST = upstream.cutoff(NOW, 7)


def test_a_new_tesseract_must_be_old_enough_and_allowed(github):
    name = "tesseract-ocr-w64-setup-{}.exe"
    github("tesseract-ocr/tesseract", name.format("5.5.8.20270204"), days=2)
    github("tesseract-ocr/tesseract", name.format("5.5.7.20270110"), days=27)
    github("tesseract-ocr/tesseract", name.format("6.0.0.20270101"), days=30)
    github("tesseract-ocr/tesseract", name.format("5.6.0.20270102"), days=30, prerelease=True)
    github("tesseract-ocr/tesseract", "tesseract-5.5.9-source.exe", days=30)
    found, beyond = upstream.tesseract(ROW, NEWEST, "6")
    assert found.new == "5.5.7.20270110" and found.size == 5 and beyond == "6.0.0.20270101"
    assert found.source["url"].endswith("setup-5.5.7.20270110.exe") and found.source["id"] == "tesseract"


def test_nothing_new_and_a_wrong_checksum(github):
    github("tesseract-ocr/tesseract", "tesseract-ocr-w64-setup-5.5.6.20261219.exe", days=40)
    assert upstream.tesseract(ROW, NEWEST, "6") == (None, "")
    github("tesseract-ocr/tesseract", "tesseract-ocr-w64-setup-5.5.7.20270110.exe", days=20, digest="sha256:" + "0" * 64)
    with pytest.raises(RuntimeError, match="checksum"):
        upstream.tesseract(ROW, NEWEST, "6")


def test_language_model_changes_with_its_file(github):
    old, new = "a" * 40, "b" * 40
    row = {**ROW, "id": "tessdata-ben", "version": "4.1.0", "url": f"{upstream.RAW}/tesseract-ocr/tessdata_best/{old}/ben.traineddata"}
    base = f"{upstream.API}/tesseract-ocr/tessdata_best/commits?path=ben.traineddata"
    until = NEWEST.strftime("%Y-%m-%dT%H:%M:%SZ")
    first = json.dumps([{"sha": old, "commit": {"committer": {"date": "2018-01-01T00:00:00Z"}}}]).encode()
    github.files[f"{base}&sha={old}&per_page=1"] = github.files[f"{base}&until={until}&per_page=1"] = first
    assert upstream.model(row, NEWEST) is None
    github.files[f"{base}&until={until}&per_page=1"] = json.dumps(
        [{"sha": new, "commit": {"committer": {"date": "2027-01-15T10:00:00Z"}}}]
    ).encode()
    github.files[f"{upstream.RAW}/tesseract-ocr/tessdata_best/{new}/ben.traineddata"] = b"better model"
    found = upstream.model(row, NEWEST)
    assert found.new == "4.1.0.20270115" and new in found.source["url"] and Version(found.new) > Version("4.1.0")


def test_python_comes_with_its_published_checksum(github, monkeypatch):
    data, prefix = b"python", "https://github.com/astral-sh/python-build-standalone/releases/download/20270120"
    name = "cpython-3.12.17+20270120-x86_64-pc-windows-msvc-install_only.tar.gz"
    row = {**ROW, "id": "python", "version": "3.12.16+20261215"}
    # The newest build is only a day old, but the one before it can be used
    monkeypatch.setattr(upstream, "tags", lambda repository: ["20261215", "20270205", "20270120", "latest-release"])
    other = name.replace("3.12.17", "3.13.9")
    github.files[f"{prefix}/SHA256SUMS"] = f"{hashlib.sha256(data).hexdigest()}  {name}\n{'1' * 64}  {other}\n".encode()
    github.files[f"{prefix}/{name.replace('+', '%2B')}"] = data
    found = upstream.python(row, NEWEST, "3.13")
    assert (found.old, found.new, found.source["version"]) == ("3.12.16", "3.12.17", "3.12.17+20270120")
    assert upstream.python({**row, "version": "3.12.17+20270120"}, NEWEST, "3.13") is None
    assert upstream.python(row, NOW - timedelta(days=60), "3.13") is None


# -- when is a release due -----------------------------------------------------------


def manifest(age: int = 3, valid: int = 360, **versions: str) -> dict:
    current = {**auto_update.current_versions(), **versions}
    return {
        "issued_at": (NOW - timedelta(days=age)).isoformat(), "expires_at": (NOW + timedelta(days=valid)).isoformat(),
        "releases": [{"component": n, "version": v, "channel": "stable"} for n, v in current.items()],
    }  # fmt: skip


def due(published: dict | None, **groups: list[str]) -> list[str]:
    plan = {
        "published": auto_update.published_versions(published),
        "groups": {name: {"changes": [{"name": c, "from": "1", "to": "2"} for c in names]} for name, names in groups.items()},
    }
    return auto_update.decide(plan, published, POLICY, NOW)


def test_small_libraries_wait_and_important_parts_do_not():
    assert due(manifest()) == []
    assert due(manifest(), program=["certifi"]) == []
    assert due(manifest(age=30), program=["certifi"]) == ["Program changed"]
    assert due(manifest(), tesseract=["Tesseract"]) == ["Tesseract changed"]
    assert len(due(manifest(), **{"ocr-pipeline": ["ocrmypdf"], "program": ["certifi"]})) == 2


def test_other_reasons_for_a_release():
    assert due(None) == ["nothing is published yet"]
    assert due(manifest(valid=100)) == ["the published list must be renewed"]
    assert due(manifest(app="0.9.0")) == ["newer than the published version: app"]


# -- changing the project --------------------------------------------------------------


def package(project: Path, target: Path, name: str) -> Path:
    """A small package with a file at every place that belongs to the part."""
    from app.updates.components import component

    program = target / "program"
    for item in component(name).paths:
        path = program / item
        (path.parent if path.suffix else path).mkdir(parents=True, exist_ok=True)
        (path if path.suffix else path / "file.txt").write_text(name)
    return program


@pytest.fixture
def project(tmp_path):
    """A copy of this project as a git repository, with a signing key of its own."""
    if shutil.which("git") is None:
        pytest.skip("git is not available")
    folder = tmp_path / "project"
    skip = shutil.ignore_patterns("build", "dist", "downloads", "__pycache__", ".git", "images", "data", "training", "*.traineddata")
    shutil.copytree(ROOT, folder, ignore=skip)
    key = Ed25519PrivateKey.generate()
    public = public_bytes(key.public_key())
    (folder / "app/updates/trusted_keys.py").write_text(f"TRUSTED_KEYS = {{{key_id(public)!r}: {base64.b64encode(public).decode()!r}}}\n")
    (tmp_path / "key.pem").write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    for command in (["init", "-q", "-b", "main"], ["config", "user.name", "t"], ["config", "user.email", "t@example.com"],
                    ["add", "-A"], ["commit", "-q", "-m", "start"]):  # fmt: skip
        subprocess.run(["git", *command], cwd=folder, check=True, capture_output=True)
    return folder


def new_plan() -> dict:
    """OCRmyPDF, Tesseract and certifi have new versions."""
    text = raise_versions(LOCK_TEXT, ocrmypdf="17.99.0", certifi="2099.1.1")
    lock = {item["id"]: item for item in json.loads(config.LOCK.read_text(encoding="utf-8"))["files"]}
    row = next(row for row in json.loads(config.SOURCES.read_text(encoding="utf-8")) if row["id"] == "tesseract")
    row = {**row, "version": "5.99.0.20990110", "url": "https://github.com/x/tesseract-5.99.0.exe"}
    changes = auto_update.library_changes(LOCK_TEXT, text)
    return {
        "date": "2027-02-06", "lock": text, "beyond": [], "reasons": ["test"], "published": auto_update.current_versions(),
        "groups": {
            "tesseract": {"changes": [{"name": "Tesseract", "from": "5.5.6", "to": "5.99.0"}],
                          "sources": [{"row": row, "size": 5, "sha256": "ab" * 32}]},
            **{name: {"changes": items, "sources": []} for name, items in changes.items()},
        },
        "entries": {
            "ocrmypdf==17.99.0": {**lock["pypi-ocrmypdf"], "version": "17.99.0"},
            "certifi==2099.1.1": {**lock["pypi-certifi"], "version": "2099.1.1"},
        },
    }  # fmt: skip


def publish(project: Path, tmp_path: Path, plan: dict, accepted: list[str], packages: dict[str, str], *, key: bool = True):
    release, folder = tmp_path / "release", tmp_path / "plan"
    for path in (release, folder):
        shutil.rmtree(path, ignore_errors=True)
        path.mkdir()
    (folder / "plan.json").write_text(json.dumps(plan))
    (release / "result.json").write_text(json.dumps({"accepted": accepted, "rejected": {}}))
    for name in ("BanglaOCRStudio_Setup_x64.exe", "BanglaOCRStudio_Portable_x64.zip", "build-report.md"):
        (release / name).write_bytes(b"x")
    sys.path.insert(0, str(ROOT / "publisher"))
    from package_component import pack

    for name, version in packages.items():
        pack(package(project, tmp_path / name, name), name, release / f"{name}-{version}-win_amd64.zip")
    environment = {**os.environ, "UPDATE_SIGNING_KEY": (tmp_path / "key.pem").read_text() if key else ""}
    command = [sys.executable, "publisher/auto_publish.py", "--plan", str(folder), "--release", str(release), "--repo", "o/r", "--dry-run"]
    return subprocess.run(command, cwd=project, env=environment, capture_output=True, text=True, encoding="utf-8")


def test_publishing_only_what_changed(project, tmp_path):
    result = publish(
        project, tmp_path, new_plan(), ["tesseract", "ocr-pipeline", "program"],
        {"tesseract": "5.99.0.20990110", "ocr-pipeline": "17.99.0", "app": NEXT_APP},
    )  # fmt: skip
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"v{NEXT_APP}: " in result.stdout and "Signature: valid" in result.stdout and "was not published" in result.stdout
    assert "model-ben" not in result.stdout
    show = subprocess.run(["git", "show", "--stat", "HEAD"], cwd=project, capture_output=True, text=True).stdout
    changed = {"vendor-lock.json", "requirements.lock", "requirements.txt", "CHANGELOG.md", "app/version.py", "scripts/sources.json", "scripts/part_versions.json"}
    assert "Automatic update" in show and all(name in show for name in changed)
    assert f'APP_VERSION = "{NEXT_APP}"' in (project / "app/version.py").read_text()
    assert "ocrmypdf==17.99.0" in (project / "requirements.txt").read_text()
    assert f"## {NEXT_APP} (2027-02-06), automatic update" in (project / "CHANGELOG.md").read_text(encoding="utf-8")
    lock = {item["id"]: item for item in json.loads((project / "vendor-lock.json").read_text(encoding="utf-8"))["files"]}
    assert lock["tesseract"]["sha256"] == "ab" * 32 and lock["tesseract"]["file"] == "tesseract-5.99.0.exe"
    assert json.loads((project / "scripts/part_versions.json").read_text())["ocr-pipeline"] == "17.99.0"


def test_rejected_groups_stay_as_they_are(project, tmp_path):
    result = publish(project, tmp_path, new_plan(), ["tesseract"], {"tesseract": "5.99.0.20990110"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert re.search(rf"v{re.escape(APP)}-parts-\d{{8}}-\d{{4}}: tesseract;", result.stdout)
    assert f'APP_VERSION = "{APP}"' in (project / "app/version.py").read_text()
    assert f"ocrmypdf=={OCRMYPDF}" in (project / "requirements.txt").read_text()


def test_the_build_job_cannot_choose_what_is_published(project, tmp_path):
    missing = publish(project, tmp_path, new_plan(), ["tesseract"], {"ocr-pipeline": "99.0"})
    assert missing.returncode and "did not deliver tesseract-5.99.0.20990110" in missing.stderr


def test_publishing_without_the_key_explains_itself(project, tmp_path):
    result = publish(project, tmp_path, new_plan(), ["tesseract"], {"tesseract": "5.99.0.20990110"}, key=False)
    assert result.returncode and "UPDATE_SIGNING_KEY" in result.stderr
    assert not subprocess.run(["git", "status", "--porcelain"], cwd=project, capture_output=True).stdout


# -- building with fallback ----------------------------------------------------------


def test_what_breaks_the_program_is_left_out(monkeypatch, tmp_path):
    tried = []

    def attempt(plan, groups, output, older):
        tried.append(list(groups))
        output.mkdir(exist_ok=True)
        if "ocr-pipeline" in groups:
            raise RuntimeError("Build and automated tests failed with code 1")

    monkeypatch.setattr(auto_update, "_attempt", attempt)
    (tmp_path / "plan").mkdir()
    (tmp_path / "plan/plan.json").write_text(json.dumps(new_plan()))
    auto_update.build(tmp_path / "plan", tmp_path / "release", None)
    result = json.loads((tmp_path / "release/result.json").read_text())
    assert result["accepted"] == ["tesseract", "program"] and list(result["rejected"]) == ["ocr-pipeline"]
    assert tried == [["tesseract", "ocr-pipeline", "program"], ["tesseract"], ["tesseract", "ocr-pipeline"], ["tesseract", "program"]]


def test_the_build_does_not_see_github(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("KEPT", "yes")
    auto_update._run("test", [sys.executable, "-c", "import os; assert 'GITHUB_OUTPUT' not in os.environ and os.environ['KEPT']"])


def test_a_broken_program_is_never_published(monkeypatch, tmp_path):
    def attempt(*arguments):
        raise RuntimeError("no")

    monkeypatch.setattr(auto_update, "_attempt", attempt)
    (tmp_path / "plan.json").write_text(json.dumps({**new_plan(), "groups": {}}))
    with pytest.raises(SystemExit):
        auto_update.build(tmp_path, tmp_path / "release", None)


# -- licences and messages ---------------------------------------------------------------


def test_an_unknown_licence_stops_the_build(tmp_path):
    licenses.check_licenses([{"name": "a", "license": "MIT"}, {"name": "b", "license": "BSD-3-Clause AND Zlib"}])
    with pytest.raises(SystemExit, match="evil"):
        licenses.check_licenses([{"name": "evil", "license": "Commercial, all rights reserved"}])
    (tmp_path / "libtiff-6.dll").touch()
    licenses.check_dlls(tmp_path)
    (tmp_path / "libnew-1.dll").touch()
    with pytest.raises(SystemExit, match="libnew"):
        licenses.check_dlls(tmp_path)


def test_a_second_try_before_the_owner_is_told():
    fine = {"check": "success", "build": "success", "install": "success", "publish": "success"}
    again = auto_report.worth_another_try
    assert not again(fine, True, False)
    assert again({**fine, "build": "failure", "install": "skipped", "publish": "skipped"}, False, False)
    assert not again({**fine, "build": "failure", "install": "skipped", "publish": "skipped"}, False, True)
    assert not again({**fine, "publish": "failure"}, False, False)  # without the key, trying again is no use
    assert again({**fine, "publish": "failure"}, True, False)
    assert not again({**fine, "build": "cancelled", "install": "skipped", "publish": "skipped"}, False, False)


def test_release_notes_in_both_languages(monkeypatch, tmp_path):
    file = tmp_path / "CHANGELOG.md"
    monkeypatch.setattr(auto_update, "CHANGELOG", file)
    file.write_text(
        "# Changelog\n\n## 2.0.0 (2027-01-01)\n\n- New.\n\nবাংলা\u09df:\n\n- নতুন।\n\n## 1.0.0 (2026-12-25)\n\nFirst.\n", encoding="utf-8"
    )
    assert auto_update.changelog("2.0.0") == {"en": "- New.", "bn": "- নতুন।"}
    assert auto_update.changelog("1.0.0") == {"en": "First."} and auto_update.changelog("3.0.0") == {}


def test_the_owner_hears_only_about_what_matters():
    fine = {"check": "success", "build": "success", "publish": "success"}
    empty = {"groups": {}, "beyond": []}
    say = auto_report.describe
    assert say(fine, empty, {}, True, "https://run") == ""
    assert say({"check": "success", "build": "skipped", "publish": "skipped"}, empty, {}, False, "https://run") == ""
    assert "UPDATE_SIGNING_KEY" in say({**fine, "publish": "failure"}, empty, {}, False, "https://run")
    assert "শেষ হয়নি" in say({**fine, "build": "failure", "publish": "skipped"}, empty, {}, False, "https://run")
    text = say(fine, {**new_plan(), "beyond": [{"name": "ocrmypdf", "version": "18.0.0"}]}, {"tesseract": "x"}, True, "https://run")
    assert "ocrmypdf 18.0.0" in text and "Tesseract 5.5.6 → 5.99.0" in text and "https://run" in text
