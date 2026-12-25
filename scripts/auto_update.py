"""The weekly automatic update, without the publishing.

    python scripts/auto_update.py find --plan plan
    python scripts/auto_update.py build --plan plan --output release      on Windows

``find`` asks the official sources for new versions and decides whether a
release is due. ``build`` puts them into the program, builds it, runs every
test and packs the parts that changed. If the tests fail with everything new,
it adds one group at a time and leaves out what breaks the program.

``apply`` is the only place that changes files of the project. The publishing
job, which holds the signing key, runs it again by itself and takes nothing
from the build but finished packages.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import traceback
import unicodedata
import urllib.error
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from packaging.version import Version

from scripts import upstream
from scripts.config import (
    LOCK,
    PART_VERSIONS,
    REQUIREMENTS,
    ROOT,
    SOURCES,
    block_version,
    canonical,
    lock_blocks,
    package_groups,
)
from scripts.make_vendor_lock import components_of, source_entry, write

GROUPS = ("tesseract", "models", "fonts", "ocr-pipeline", "pdf-engine", "program")
LIBRARIES = ("ocr-pipeline", "pdf-engine", "program")  # groups that come from PyPI
SHOWN = {
    "tesseract": "Tesseract", "models": "Language models", "fonts": "Noto Sans Bengali",
    "ocr-pipeline": "OCRmyPDF and its libraries", "pdf-engine": "PDF libraries", "program": "Program",
}  # fmt: skip
HEADLINES = {"ocrmypdf", "pymupdf"}  # worth a release of their own; other libraries wait and come together
RENEW_BEFORE = timedelta(days=180)  # the published list expires after a year
POLICY = ROOT / "automation.toml"
VERSION_FILE = ROOT / "app" / "version.py"
CHANGELOG = ROOT / "CHANGELOG.md"
DIRECT = ROOT / "requirements.txt"
DEVELOPMENT = ROOT / "requirements-dev.txt"
CHANGED_FILES = (LOCK, PART_VERSIONS, REQUIREMENTS, SOURCES, VERSION_FILE, CHANGELOG, DIRECT)


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def app_version() -> str:
    return re.search(r'^APP_VERSION = "([^"]+)"', VERSION_FILE.read_text(encoding="utf-8"), re.MULTILINE).group(1)  # type: ignore[union-attr]


def repository() -> str:
    """OWNER/REPO, from GitHub or from the program's own configuration."""
    address = load(ROOT / "app_config.json")["source_code_url"]
    return os.environ.get("GITHUB_REPOSITORY") or address.removeprefix("https://github.com/").strip("/")


# -- what is published now --------------------------------------------------


def published(address: str) -> tuple[bytes, bytes] | None:
    """The list that users see, and its signature. ``None`` before the first release."""
    from app.updates.signing import verify
    from app.updates.trusted_keys import TRUSTED_KEYS

    try:
        raw, signature = upstream.get(address), upstream.get(address + ".sig")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    verify(raw, signature, TRUSTED_KEYS)
    return raw, signature


def published_versions(manifest: dict[str, Any] | None) -> dict[str, str]:
    newest: dict[str, str] = {}
    for release in (manifest or {}).get("releases", []):
        name, version = release["component"], release["version"]
        if release["channel"] == "stable" and (name not in newest or Version(version) > Version(newest[name])):
            newest[name] = version
    return newest


# -- looking for new versions ------------------------------------------------


def _direct(path: Path) -> dict[str, str]:
    return dict(re.findall(r"^([A-Za-z0-9._-]+)==(\S+)", path.read_text(encoding="utf-8"), re.MULTILINE))


def _compile(direct: list[str], development: list[str], constraints: list[str], *options: str) -> str:
    """Let uv find versions that fit together on 64-bit Windows."""
    with tempfile.TemporaryDirectory() as folder:
        for name, lines in (
            ("requirements.txt", direct), ("requirements-dev.txt", development), ("constraints.txt", constraints)
        ):  # fmt: skip
            Path(folder, name).write_text("\n".join(lines) + "\n", encoding="utf-8")
        command = [
            shutil.which("uv") or "uv", "pip", "compile", "requirements.txt", "requirements-dev.txt", "--constraints",
            "constraints.txt", "--python-platform", "x86_64-pc-windows-msvc", "--python-version", "3.12",
            "--only-binary", ":all:", "--no-header", "--quiet", "--no-config", "--default-index", "https://pypi.org/simple",
            *options,
        ]  # fmt: skip
        result = subprocess.run(command, cwd=folder, capture_output=True, text=True, encoding="utf-8", check=False)
    if result.returncode:
        raise RuntimeError(f"uv found no versions that fit together:\n{result.stderr[-3000:]}")
    text = re.sub(r"^ +# +-c constraints\.txt\n", "", result.stdout, flags=re.MULTILINE)
    return re.sub(r"# via\n +# +(\S.*)\n(?! +#)", r"# via \1\n", text)  # one name fits on the same line


def new_lock(policy: dict[str, Any], newest: datetime) -> str:
    """requirements.lock as it would be with every allowed new version."""
    old = {name: block_version(block) for name, block in lock_blocks(REQUIREMENTS.read_text(encoding="utf-8")).items()}
    tools = package_groups(REQUIREMENTS.read_text(encoding="utf-8"))["build tools"]
    fixed = {canonical(name) for name in (*policy["hold"], *_direct(DEVELOPMENT), *tools)} & set(old)
    below = {canonical(name): limit for name, limit in policy["below"].items()}

    wanted = [
        f"{name}=={version}" if canonical(name) in fixed
        else f"{name}<{below[canonical(name)]}" if canonical(name) in below else name
        for name, version in _direct(DIRECT).items()
    ]  # fmt: skip
    development = [f"{name}=={version}" for name, version in _direct(DEVELOPMENT).items()]
    pins = [f"{name}=={old[name]}" for name in sorted(fixed)]
    late = (newest + timedelta(days=3650)).strftime("%Y-%m-%d")
    options = ["--exclude-newer", newest.strftime("%Y-%m-%dT%H:%M:%SZ")]
    for name in fixed:  # chosen by hand, so they may be newer than the waiting period
        options += ["--exclude-newer-package", f"{name}={late}"]
    found = {n: block_version(b) for n, b in lock_blocks(_compile(wanted, development, pins, *options)).items()}
    # Never go back to an older version than the one in use.
    best = {name: max(version, old.get(name, version), key=Version) for name, version in found.items()}
    exact = [f"{name}=={best[canonical(name)]}" for name in _direct(DIRECT)]
    return _compile(exact, development, [f"{n}=={v}" for n, v in sorted(best.items())], "--generate-hashes")


def library_changes(old_text: str, new_text: str) -> dict[str, list[dict[str, str]]]:
    """Group -> packages that change, appear or disappear."""
    old, new = lock_blocks(old_text), lock_blocks(new_text)
    before, after = package_groups(old_text), package_groups(new_text)
    changes: dict[str, list[dict[str, str]]] = {}
    for group in LIBRARIES:
        for name in sorted({*before[group], *after[group]}):
            was = block_version(old[name]) if name in before[group] else ""
            now = block_version(new[name]) if name in after[group] else ""
            if was != now:
                changes.setdefault(group, []).append({"name": name, "from": was, "to": now})
    return changes


def find_changes(policy: dict[str, Any], now: datetime) -> dict[str, Any]:
    newest = upstream.cutoff(now, int(policy["wait_days"]))
    below, hold = policy["below"], {canonical(name) for name in policy["hold"]}
    report_from = {**below, **policy.get("looked_at_until", {})}
    rows = {row["id"]: row for row in load(SOURCES)}
    groups: dict[str, dict[str, Any]] = {}
    beyond: list[dict[str, str]] = []

    def add(group: str, name: str, found: upstream.Found | None) -> None:
        if found is not None:
            data = groups.setdefault(group, {"changes": [], "sources": []})
            data["changes"].append({"name": name, "from": found.old, "to": found.new})
            data["sources"].append({"row": found.source, "size": found.size, "sha256": found.sha256})

    if "tesseract" not in hold:
        found, later = upstream.tesseract(rows["tesseract"], newest, below["tesseract"])
        add("tesseract", "Tesseract", found)
        beyond += [{"name": "Tesseract", "version": later}] if later and Version(later) >= Version(report_from["tesseract"]) else []
    if "fonts" not in hold:
        found, later = upstream.font(rows["font-bengali"], newest, below["fonts"])
        add("fonts", "Noto Sans Bengali", found)
        beyond += [{"name": "Noto Sans Bengali", "version": later}] if later and Version(later) >= Version(report_from["fonts"]) else []
    if "models" not in hold:
        for code, name in (("ben", "Bengali model"), ("eng", "English model"), ("osd", "Page direction model")):
            add("models", name, upstream.model(rows[f"tessdata-{code}"], newest))
    if "python" not in hold:
        add("program", "Python", upstream.python(rows["python"], newest, below["python"]))

    old_text = REQUIREMENTS.read_text(encoding="utf-8")
    text = new_lock(policy, newest)
    for group, changes in library_changes(old_text, text).items():
        groups.setdefault(group, {"changes": [], "sources": []})["changes"] += changes
    known, used = {item["id"]: item for item in load(LOCK)["files"]}, components_of(text)
    entries = {}
    for name, block in lock_blocks(text).items():
        version = block_version(block)
        if known.get(f"pypi-{name}", {}).get("version") != version:
            entries[f"{name}=={version}"] = upstream.pypi_entry(name, version, block, used[name])
    for name in below:
        if name not in ("python", "tesseract", "models", "fonts") and canonical(name) not in hold:
            later = upstream.newer_than_allowed(name, report_from[name], newest)
            beyond += [{"name": name, "version": later}] if later else []
    return {"groups": {g: groups[g] for g in GROUPS if g in groups}, "lock": text, "entries": entries, "beyond": beyond}


def is_urgent(groups: dict[str, Any]) -> bool:
    """False if only small libraries changed."""
    if {"tesseract", "models", "fonts"} & set(groups):
        return True
    return any(change["name"] in HEADLINES for group in groups.values() for change in group["changes"])


def decide(plan: dict[str, Any], manifest: dict[str, Any] | None, policy: dict[str, Any], now: datetime) -> list[str]:
    """Why a release is due. Empty if it is not. May drop changes that can wait."""
    reasons = []
    if manifest is None:
        reasons.append("nothing is published yet")
    else:
        if datetime.fromisoformat(manifest["expires_at"]) - now < RENEW_BEFORE:
            reasons.append("the published list must be renewed")
        released = plan["published"]
        ahead = [n for n, v in current_versions().items() if n not in released or Version(v) > Version(released[n])]
        if ahead:
            reasons.append(f"newer than the published version: {', '.join(ahead)}")
        age = now - datetime.fromisoformat(manifest["issued_at"])
        if not reasons and plan["groups"] and not is_urgent(plan["groups"]) and age < timedelta(days=policy["quiet_days"]):
            plan["groups"] = {}  # they are found again next week
    reasons += [f"{SHOWN[name]} changed" for name in plan["groups"]]
    return reasons


def current_versions() -> dict[str, str]:
    from scripts.build import registry_entries

    entries = registry_entries()
    entries["app"]["version"] = app_version()  # may have changed since the module was loaded
    return {name: entry["version"] for name, entry in entries.items()}


# -- putting them into the project -------------------------------------------


def _next(current: str, released: str, base: str) -> str:
    """The version of a part whose contents changed: 17.15.1, 17.15.1.1, 17.15.1.2, 17.16.0."""
    if Version(base) > Version(current):
        return base
    if Version(current) > Version(released):  # not published yet, so its contents may still change
        return current
    return f"{base}.{int(current.removeprefix(base).lstrip('.') or 0) + 1}" if current.startswith(base) else base


def _next_month(current: str, released: str, today: date) -> str:
    """2026.12.1, 2026.12.2, 2027.1.1"""
    if Version(current) > Version(released):
        return current
    month = f"{today.year}.{today.month}."
    return f"{month}{int(current.removeprefix(month)) + 1}" if current.startswith(month) else f"{month}1"


def _next_patch(current: str, released: str) -> str:
    if Version(current) > Version(released):
        return current
    major, minor, patch = Version(current).release[:3]
    return f"{major}.{minor}.{patch + 1}"


def compose_lock(old_text: str, new_text: str, accepted: set[str]) -> str:
    """Take the new entry of a package only if every part that contains it is updated."""
    old, new = lock_blocks(old_text), lock_blocks(new_text)
    before, after = package_groups(old_text), package_groups(new_text)
    chosen = []
    for name in sorted({*old, *new}):
        owners = {group for group in LIBRARIES if name in before[group] or name in after[group]}
        block = new.get(name) if owners and owners <= accepted else old.get(name)
        if block:
            chosen.append(block)
    return "\n".join(chosen) + "\n"


def summary(changes: list[dict[str, str]], most: int = 6) -> str:
    parts = []
    for change in changes[:most]:
        old, new = change["from"], change["to"]
        parts.append(f"{change['name']} {old} → {new}" if old and new else f"+ {change['name']} {new}" if new else f"− {change['name']}")
    rest = len(changes) - most
    return ", ".join(parts) + (f" (+{rest})" if rest > 0 else "")


def apply(plan: dict[str, Any], accepted: list[str]) -> None:
    """Change the project's own files so that the next build contains the new versions."""
    unknown = set(accepted) - set(plan["groups"])
    if unknown:
        raise SystemExit(f"these groups are not in the plan: {unknown}")
    if not accepted:
        return
    groups, today = {name: plan["groups"][name] for name in accepted}, date.fromisoformat(plan["date"])
    replaced = {item["row"]["id"]: item for group in groups.values() for item in group["sources"]}
    save(SOURCES, [replaced[row["id"]]["row"] if row["id"] in replaced else row for row in load(SOURCES)])

    old_text = REQUIREMENTS.read_text(encoding="utf-8")
    text = compose_lock(old_text, plan["lock"], set(accepted))
    REQUIREMENTS.write_text(text, encoding="utf-8", newline="\n")
    versions = {name: block_version(block) for name, block in lock_blocks(text).items()}
    lines = DIRECT.read_text(encoding="utf-8")
    for name in _direct(DIRECT):
        lines = re.sub(rf"^{re.escape(name)}==\S+", f"{name}=={versions[canonical(name)]}", lines, flags=re.MULTILINE)
    DIRECT.write_text(lines, encoding="utf-8", newline="\n")

    known, used = {item["id"]: item for item in load(LOCK)["files"]}, components_of(text)
    files = []
    for row in load(SOURCES):
        item = replaced.get(row["id"])
        files.append(source_entry(row, item["size"], item["sha256"]) if item else known[row["id"]])
    for name, version in versions.items():
        entry = known.get(f"pypi-{name}")
        if entry is None or entry["version"] != version:
            entry = plan["entries"][f"{name}=={version}"]
        files.append({**entry, "component": used[name]})
    write(files)

    parts, released = load(PART_VERSIONS), plan["published"]
    if "ocr-pipeline" in groups:
        name = "ocr-pipeline"
        parts[name] = _next(parts[name], released.get(name, parts[name]), versions["ocrmypdf"])
    if "pdf-engine" in groups:
        name = "pdf-engine"
        parts[name] = _next_month(parts[name], released.get(name, parts[name]), today)
    save(PART_VERSIONS, parts)
    title = f"## {plan['date']}, automatic update"
    if "program" in groups:
        current = app_version()
        version = _next_patch(current, released.get("app", current))
        source = VERSION_FILE.read_text(encoding="utf-8")
        VERSION_FILE.write_text(source.replace(f'APP_VERSION = "{current}"', f'APP_VERSION = "{version}"'), encoding="utf-8", newline="\n")
        if version != current:
            title = f"## {version} ({plan['date']}), automatic update"
    entry = "\n".join([title, "", *(f"- {SHOWN[name]}: {summary(data['changes'], 40)}" for name, data in groups.items()), ""])
    head, rest = CHANGELOG.read_text(encoding="utf-8").split("\n\n", 1)
    CHANGELOG.write_text(f"{head}\n\n{entry}\n{rest}", encoding="utf-8", newline="\n")


def changelog(version: str) -> dict[str, str]:
    """What CHANGELOG.md says about a version. The Bengali part follows a line that says "বাংলায়:"."""
    text = unicodedata.normalize("NFC", CHANGELOG.read_text(encoding="utf-8"))  # keyboards write য় in two ways
    section = re.search(rf"^## {re.escape(version)}\b.*?\n\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    english, _, bengali = section.group(1).partition("বাংলায়:\n") if section else ("", "", "")
    return {language: notes.strip() for language, notes in (("en", english), ("bn", bengali)) if notes.strip()}


def notes_for(plan: dict[str, Any], accepted: list[str], component: str) -> dict[str, str]:
    """What users read about a new version of a part."""
    group = "models" if component.startswith("model-") else "program" if component == "app" else component
    changes = plan["groups"][group]["changes"] if group in accepted else []
    if component.startswith("model-"):
        shown = {"model-ben": "Bengali model", "model-eng": "English model", "model-osd": "Page direction model"}
        changes = [change for change in changes if change["name"] == shown.get(component)]
    if changes:
        return {"en": f"{summary(changes)}.", "bn": f"{summary(changes)}।"}
    return changelog(app_version()) if component == "app" else {}


# -- commands ------------------------------------------------------------------


def _output(**values: str) -> None:
    """Pass results on to the next jobs."""
    for name, value in values.items():
        print(f"{name}={value}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            stream.writelines(f"{name}={value}\n" for name, value in values.items())


def find(folder: Path, address: str, force: bool) -> None:
    now = datetime.now(UTC)
    policy = tomllib.loads(POLICY.read_text(encoding="utf-8"))
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    current = published(address)
    if current is not None:
        (folder / "updates.json").write_bytes(current[0])
        (folder / "updates.json.sig").write_bytes(current[1])
    manifest = json.loads(current[0]) if current else None
    plan = {"date": now.date().isoformat(), "published": published_versions(manifest), **find_changes(policy, now)}
    reasons = decide(plan, manifest, policy, now)
    if force:
        reasons.append("started by hand")
    plan["reasons"] = reasons
    save(folder / "plan.json", plan)
    for name, data in plan["groups"].items():
        print(f"{SHOWN[name]}: {summary(data['changes'], 40)}")
    for item in plan["beyond"]:
        print(f"needs a person: {item['name']} {item['version']}")
    print("A release is due: " + "; ".join(reasons) if reasons else "Everything is up to date.")
    _output(due="true" if reasons else "false")


def _restore() -> None:
    names = [path.relative_to(ROOT).as_posix() for path in CHANGED_FILES]
    subprocess.run(["git", "checkout", "--", *names], cwd=ROOT, check=True)


def _run(name: str, command: list[str]) -> None:
    """Run other people's software. It has no business with GitHub, so it is not told that it runs there."""
    print(f"\n==== {name}", flush=True)
    environment = {key: value for key, value in os.environ.items() if not key.startswith(("GITHUB_", "ACTIONS_", "RUNNER_"))}
    result = subprocess.run(command, cwd=ROOT, env=environment, check=False)
    if result.returncode:
        raise RuntimeError(f"{name} failed with code {result.returncode}")


def _attempt(plan: dict[str, Any], groups: list[str], output: Path, older: Path | None) -> None:
    """Build and test the program with some of the new versions. Raises if anything fails."""
    _restore()
    apply(plan, groups)
    shutil.rmtree(output, ignore_errors=True)
    shell = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    _run("Build and automated tests", [*shell, "build_windows.ps1", "-Clean"])
    python = str(ROOT / "build" / "venv" / "Scripts" / "python.exe")
    program, released = ROOT / "dist" / "BanglaOCRStudio", plan["published"]
    entries = load(program / "component-registry.json")["components"]
    for name, entry in entries.items():
        if name not in released or Version(entry["version"]) > Version(released[name]):
            _run(f"Pack {name}", [python, "publisher/package_component.py", "--build", str(program), "--component", name, "--output", str(output)])
    check = [python, "scripts/check_update.py", "--packages", str(output), "--program", str(program)]
    _run("Update an older copy", [*check, "--older", str(older)] if older else check)
    results = output / "reports"
    setup = ROOT / "dist" / "BanglaOCRStudio_Setup_x64.exe"
    _run("Install, use and uninstall", [*shell, "tests/clean_machine/check.ps1", "-Setup", str(setup), "-Results", str(results), "-BuildServer"])
    for path in (ROOT / "dist").iterdir():
        if path.is_file():
            shutil.copy2(path, output)


def build(folder: Path, output: Path, older: Path | None) -> None:
    plan = load(folder / "plan.json")
    offered, rejected = list(plan["groups"]), {}
    accepted: list[str] = []
    try:
        _attempt(plan, offered, output, older)
        accepted = offered
    except Exception as error:
        traceback.print_exc()
        if not offered:
            raise SystemExit("The program itself does not build, so nothing is published.") from error
        print("\nThe new versions do not work together. Trying them one group at a time.", flush=True)
        finished: list[str] | None = None  # what the output folder contains
        for group in offered:
            try:
                _attempt(plan, [*accepted, group], output, older)
                accepted.append(group)
                finished = list(accepted)
            except Exception as problem:
                traceback.print_exc()
                rejected[group] = str(problem)
                finished = None
        if finished is None:
            _attempt(plan, accepted, output, older)
    save(output / "result.json", {"accepted": accepted, "rejected": rejected})
    useful = bool(accepted) or len(plan["reasons"]) > len(offered)
    print(f"\nIncluded: {', '.join(accepted) or 'no new versions'}. Left out: {', '.join(rejected) or 'nothing'}.")
    _output(publish="true" if useful else "false", rejected=json.dumps(rejected))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("find")
    search.add_argument("--plan", type=Path, required=True)
    search.add_argument("--published", default="", help="address of updates.json; default: the latest release on GitHub")
    search.add_argument("--force", action="store_true", help="make a release even if nothing changed")
    work = commands.add_parser("build")
    work.add_argument("--plan", type=Path, required=True)
    work.add_argument("--output", type=Path, required=True)
    work.add_argument("--older", type=Path, help="program folder of the published version, to test updating it")
    arguments = parser.parse_args()
    if arguments.command == "find":
        latest = f"https://github.com/{repository()}/releases/latest/download/updates.json"
        find(arguments.plan.resolve(), arguments.published or latest, arguments.force)
    else:
        older = arguments.older.resolve() if arguments.older and arguments.older.is_dir() else None
        build(arguments.plan.resolve(), arguments.output.resolve(), older)


if __name__ == "__main__":
    main()
