"""Build the program, the portable folder and the installer.

    python scripts/build.py all

Runs with the Windows Python of the build environment. Steps can also be run
one at a time: vendor, stage, freeze, assemble, audit, installer, portable, report.
Everything comes from vendor/downloads, so no step needs the internet.
"""

from __future__ import annotations

import argparse
import compileall
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from py_compile import PycInvalidationMode
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.paths import system_name
from app.version import APP_VERSION, PLATFORM_TAG, PYTHON_ABI
from scripts.config import (
    BUILD,
    DIST,
    DOWNLOADS,
    FROZEN,
    LOCK,
    PART_VERSIONS,
    PDF_ENGINE_PACKAGES,
    PIPELINE_PACKAGES,
    PROGRAM,
    ROOT,
    STAGE,
    lock_for,
    locked_versions,
)

COMPONENTS = STAGE / "components"
LOG = BUILD / "build.log"


def say(text: str) -> None:
    line = f"{datetime.now():%H:%M:%S}  {text}"
    print(line, flush=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")


def run(command: list[str | Path], **options: Any) -> None:
    say("$ " + subprocess.list2cmdline([str(part) for part in command]))
    done = subprocess.run([str(part) for part in command], capture_output=True, check=False, **options)
    with LOG.open("ab") as stream:
        stream.write(done.stdout + done.stderr)
    if done.returncode:
        tail = (done.stdout + done.stderr).decode("utf-8", "replace")[-3000:]
        raise SystemExit(f"{Path(str(command[0])).name} failed with code {done.returncode}\n{tail}")


def fresh(folder: Path) -> Path:
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    return folder


def vendor_files() -> dict[str, dict[str, Any]]:
    return {item["id"]: item for item in json.loads(LOCK.read_text(encoding="utf-8"))["files"]}


def vendor_path(identity: str) -> Path:
    return DOWNLOADS / vendor_files()[identity]["file"]


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


# -- steps ------------------------------------------------------------------


def check_vendor() -> None:
    """Refuse to build from anything that differs from vendor-lock.json."""
    problems = []
    for item in vendor_files().values():
        path = DOWNLOADS / item["file"]
        if not path.is_file():
            problems.append(f"missing: {item['file']}")
        elif sha256(path) != item["sha256"]:
            problems.append(f"changed: {item['file']}")
    if problems:
        raise SystemExit("Run download_dependencies.ps1 first.\n" + "\n".join(problems))
    say(f"{len(vendor_files())} downloaded files match vendor-lock.json")


def _install_packages(packages: tuple[str, ...], target: Path) -> None:
    requirements = BUILD / f"{target.name}.lock"
    requirements.write_text(lock_for(packages), encoding="utf-8")
    run(
        [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-deps", "--no-index",
         "--find-links", DOWNLOADS, "--require-hashes", "--no-compile", "--target", fresh(target), "-r", requirements]
    )  # fmt: skip
    for unused in ("bin", "Scripts", "pymupdf/mupdf-devel", "share"):
        shutil.rmtree(target / unused, ignore_errors=True)
    for pattern in ("**/*.pyi", "**/*.pxd", "**/*.pyx", "**/*.lib", "**/*.pdb"):
        for path in target.glob(pattern):
            path.unlink()
    for package in ("jsonschema", "jsonschema_specifications", "referencing"):
        shutil.rmtree(target / package / "tests", ignore_errors=True)
    # Compiled in advance, so the installed folder is never written to later.
    compileall.compile_dir(target, quiet=2, stripdir=str(target), invalidation_mode=PycInvalidationMode.UNCHECKED_HASH)


def _imports(path: Path) -> set[str]:
    import pefile

    image = pefile.PE(str(path), fast_load=True)
    image.parse_data_directories(
        [pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"], pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]]
    )
    names = set()
    for table in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
        names |= {entry.dll.decode("ascii", "replace").lower() for entry in getattr(image, table, [])}
    image.close()
    return names


def _stage_tesseract() -> None:
    """Unpack the official installer and keep what tesseract.exe needs."""
    seven_zip = BUILD / "7zip"
    if not (seven_zip / "7z.exe").exists():
        run([vendor_path("7zr"), "x", "-y", f"-o{fresh(seven_zip)}", vendor_path("7zip")])
    unpacked = fresh(BUILD / "tesseract-installer")
    run([seven_zip / "7z.exe", "x", "-y", f"-o{unpacked}", vendor_path("tesseract")])
    available = {path.name.lower(): path for path in unpacked.glob("*.dll")}
    needed, queue = set(), {"tesseract.exe"}
    while queue:
        name = queue.pop()
        needed.add(name)
        path = available.get(name, unpacked / name)
        queue |= {dll for dll in _imports(path) if dll in available and dll not in needed}
    target = fresh(COMPONENTS / "tesseract")
    for name in sorted(needed):
        shutil.copy2(available.get(name, unpacked / name), target)
    for name in ("LICENSE", "AUTHORS"):
        for path in (unpacked / "doc").glob(f"{name}*"):
            shutil.copy2(path, target)
    say(f"Tesseract: {len(needed)} of {len(available) + 1} files are needed")

    tessdata = fresh(COMPONENTS / "tessdata")
    for name in ("configs", "tessconfigs"):
        shutil.copytree(unpacked / "tessdata" / name, tessdata / name)
    shutil.copy2(unpacked / "tessdata" / "pdf.ttf", tessdata)
    for code in ("ben", "eng", "osd"):
        shutil.copy2(vendor_path(f"tessdata-{code}"), tessdata / f"{code}.traineddata")
    if "tessdata-ben_plus" in vendor_files():
        shutil.copy2(vendor_path("tessdata-ben_plus"), tessdata / "ben_plus.traineddata")


def _stage_fonts() -> None:
    target = fresh(COMPONENTS / "fonts")
    with zipfile.ZipFile(vendor_path("font-bengali")) as package:
        for face in ("Regular", "Medium", "SemiBold", "Bold"):
            name = f"NotoSansBengali/hinted/ttf/NotoSansBengali-{face}.ttf"
            (target / Path(name).name).write_bytes(package.read(name))
        (target / "OFL.txt").write_bytes(package.read("OFL.txt"))


def stage() -> None:
    """Fill build/stage/components with every separately updateable part."""
    _stage_tesseract()
    _stage_fonts()
    _install_packages(PIPELINE_PACKAGES, COMPONENTS / "ocr-pipeline")
    _install_packages(PDF_ENGINE_PACKAGES, COMPONENTS / "pdf-engine")
    write_registry(STAGE)
    say("Components are staged")


def registry_entries() -> dict[str, dict[str, Any]]:
    """Versions, and the rules that keep the parts compatible."""
    versions, files = locked_versions(), vendor_files()
    parts = json.loads(PART_VERSIONS.read_text(encoding="utf-8"))
    engine_rule = ">=2026.12"
    entries = {
        "app": {
            "version": APP_VERSION,
            "requires": {
                "tesseract": ">=5.5,<6", "ocr-pipeline": ">=17.15,<18", "pdf-engine": engine_rule,
                "model-ben": ">=4.1", "model-eng": ">=4.1", "model-osd": ">=4.0", "fonts": ">=3.0",
            },
            "details": {"Python": files["python"]["version"].split("+")[0], "Qt": versions["pyside6-essentials"]},
        },
        "tesseract": {
            "version": files["tesseract"]["version"],
            "display_version": ".".join(files["tesseract"]["version"].split(".")[:3]),
            "requires": {"app": ">=1.0,<2"},
            "details": {"Tesseract": ".".join(files["tesseract"]["version"].split(".")[:3])},
        },
        "ocr-pipeline": {
            "version": parts["ocr-pipeline"],
            "requires": {"app": ">=1.0,<2", "tesseract": ">=5.4.1", "pdf-engine": engine_rule},
            "details": {
                "OCRmyPDF": versions["ocrmypdf"], "pikepdf": versions["pikepdf"], "Pillow": versions["pillow"],
                "python-docx": versions["python-docx"], "lxml": versions["lxml"],
            },
        },
        "pdf-engine": {
            "version": parts["pdf-engine"],
            "requires": {"app": ">=1.0,<2"},
            "details": {"PyMuPDF": versions["pymupdf"], "pypdfium2": versions["pypdfium2"]},
        },
        "fonts": {"version": files["font-bengali"]["version"], "requires": {}, "details": {"Noto Sans Bengali": files["font-bengali"]["version"]}},
    }  # fmt: skip
    for code in ("ben", "eng", "osd"):
        entries[f"model-{code}"] = {
            "version": files[f"tessdata-{code}"]["version"], "requires": {"tesseract": ">=4.0"}, "details": {},
        }  # fmt: skip
    return entries


def write_registry(folder: Path) -> None:
    now = datetime.now(UTC).isoformat(timespec="seconds")
    components = {
        name: {"display_version": "", "installed_at": now, **entry} for name, entry in sorted(registry_entries().items())
    }
    data = {"schema": 1, "architecture": PLATFORM_TAG, "python_abi": PYTHON_ABI, "components": components}
    (folder / "component-registry.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def freeze() -> None:
    """Run PyInstaller for the program and for the updater."""
    fresh(FROZEN)
    env = {**os.environ, "PYTHONHASHSEED": "1", "SOURCE_DATE_EPOCH": "1767225600"}  # repeatable output
    for name in ("BanglaOCRStudio", "BanglaOCRUpdater"):
        run(
            [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN", "--distpath", FROZEN,
             "--workpath", BUILD / "pyinstaller", ROOT / "installer" / f"{name}.spec"],
            env=env, cwd=ROOT,
        )  # fmt: skip
    say("The program is frozen")


def _add_c_runtime() -> None:
    """Put Microsoft's C++ runtime where every library finds it.

    PyMuPDF needs it and does not bring it. The files come from the PySide6
    wheel and carry Microsoft's signature.
    """
    import importlib.util

    source = Path(importlib.util.find_spec("PySide6").origin).parent
    for name in ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll", "concrt140.dll"):
        if (source / name).exists():
            shutil.copy2(source / name, PROGRAM / "_internal" / name)


def assemble() -> None:
    """Put the frozen program, components, licences and manual into one folder."""
    from scripts.licenses import write_licenses

    fresh(PROGRAM)
    for old in (*DIST.glob("BanglaOCRStudio_*"), DIST / "build-report.md"):
        old.unlink(missing_ok=True)  # results of an earlier build must not be mistaken for this one's
    shutil.copytree(FROZEN / "BanglaOCRStudio", PROGRAM, dirs_exist_ok=True)
    shutil.copytree(FROZEN / "updater", PROGRAM / "updater")
    shutil.copytree(COMPONENTS, PROGRAM / "components")
    _add_c_runtime()
    for path in PROGRAM.rglob("direct_url.json"):
        path.unlink()  # would record a folder of the build computer
    shutil.copy2(ROOT / "app_config.json", PROGRAM)
    shutil.copy2(ROOT / "LICENSE", PROGRAM / "LICENSE.txt")
    docs = PROGRAM / "docs"
    docs.mkdir()
    for path in (ROOT / "docs").glob("BanglaOCRStudio_Manual*.pdf"):
        shutil.copy2(path, docs)
    write_licenses(PROGRAM)
    write_registry(PROGRAM)
    size = sum(path.stat().st_size for path in PROGRAM.rglob("*") if path.is_file())
    say(f"The program folder is ready: {size / 2**20:.0f} MB")


def audit() -> None:
    from scripts.audit import audit_program

    audit_program(PROGRAM, BUILD / "dll-audit.txt")
    say("Every DLL that the program needs is included or part of Windows 10")


def installer() -> None:
    """Compile the setup program with Inno Setup."""
    compiler = Path(os.environ.get("ISCC", BUILD / "innosetup" / "ISCC.exe"))
    if not compiler.exists():
        folder = compiler.parent
        run([vendor_path("innosetup"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", "/NOICONS",
             "/PORTABLE=1", f"/DIR={folder}"])  # fmt: skip
        for _ in range(60):
            if compiler.exists():
                break
            time.sleep(1)
    run([compiler, "/Qp", f"/DAppVersion={APP_VERSION}", f"/DProgramFolder={PROGRAM}", f"/O{DIST}",
         ROOT / "installer" / "BanglaOCRStudio.iss"])  # fmt: skip
    setup = DIST / "BanglaOCRStudio_Setup_x64.exe"
    say(f"{setup.name}: {setup.stat().st_size / 2**20:.1f} MB, SHA-256 {sha256(setup)}")


def portable() -> None:
    target = DIST / "BanglaOCRStudio_Portable_x64.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as package:
        for path in sorted(PROGRAM.rglob("*")):
            if path.is_file():
                package.write(path, f"BanglaOCRStudio/{path.relative_to(PROGRAM).as_posix()}")
        package.writestr("BanglaOCRStudio/portable.flag", "Settings and logs are kept in the UserData folder.\r\n")
    say(f"{target.name}: {target.stat().st_size / 2**20:.1f} MB, SHA-256 {sha256(target)}")


def _source_digest() -> tuple[int, str]:
    """One checksum over every source file, so a build can be matched to its source."""
    skip = {"build", "dist", "downloads", "release", "plan", "older", "__pycache__", ".git", ".pytest_cache", "LICENSES"}
    files = [
        p for p in ROOT.rglob("*")
        if p.is_file() and not skip & set(p.relative_to(ROOT).parts[:-1]) and p.name != "THIRD_PARTY_NOTICES.txt"
    ]  # fmt: skip
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda p: p.relative_to(ROOT).as_posix()):
        digest.update(f"{sha256(path)}  {path.relative_to(ROOT).as_posix()}\n".encode())
    return len(files), digest.hexdigest()


def report() -> None:
    """Write dist/build-report.md: what went in, what came out, what was checked."""
    import platform
    import xml.etree.ElementTree as ET

    files = list(vendor_files().values())
    count, digest = _source_digest()
    lines = [
        f"# Build report: Bangla OCR Studio {APP_VERSION}", "",
        f"- Built: {datetime.now(UTC):%Y-%m-%d %H:%M} UTC",
        f"- System: {system_name()}, Python {platform.python_version()}, PyInstaller {locked_versions()['pyinstaller']}",
        f"- Source: {count} files, combined SHA-256 `{digest}`",
        f"- Inputs: {len(files)} downloaded files, all equal to `vendor-lock.json`",
    ]  # fmt: skip
    dll_report = BUILD / "dll-audit.txt"
    if dll_report.exists():
        lines.append(f"- DLL check: {dll_report.read_text(encoding='utf-8').splitlines()[0]}")
    self_test = BUILD / "self-test" / "report.json"
    if self_test.exists():
        checks = json.loads(self_test.read_text(encoding="utf-8"))["checks"]
        lines.append(f"- Self-test of the packaged program: {sum(c['passed'] for c in checks)} of {len(checks)} checks passed")
    tests = BUILD / "tests.xml"
    if tests.exists():
        suite = ET.parse(tests).getroot().find("testsuite")
        bad = int(suite.get("failures", 0)) + int(suite.get("errors", 0))
        lines.append(f"- Automated tests: {suite.get('tests')} run, {bad} failed, {suite.get('skipped')} skipped")
    lines += ["", "## Results", "", "| File | Size | SHA-256 |", "|---|---|---|"]
    for path in sorted(p for p in DIST.iterdir() if p.suffix in (".exe", ".zip")):
        lines.append(f"| {path.name} | {path.stat().st_size:,} bytes | `{sha256(path)}` |")
    lines += ["", "## Inputs", "", "| Name | Version | Licence | SHA-256 |", "|---|---|---|---|"]
    lines += [f"| [{f['name']}]({f['url']}) | {f['version']} | {f['license']} | `{f['sha256']}` |" for f in files]
    (DIST / "build-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    say("build-report.md is written")


STEPS = {
    "vendor": check_vendor,
    "stage": stage,
    "freeze": freeze,
    "assemble": assemble,
    "audit": audit,
    "installer": installer,
    "portable": portable,
    "report": report,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("steps", nargs="+", choices=["all", *STEPS])
    chosen = parser.parse_args().steps
    if sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise SystemExit("Use the 64-bit Python 3.12 of the build environment.")
    for name in STEPS if "all" in chosen else chosen:
        started = time.monotonic()
        STEPS[name]()
        say(f"{name}: {time.monotonic() - started:.0f} s")


if __name__ == "__main__":
    main()
