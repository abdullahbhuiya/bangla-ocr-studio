"""Collect the licence of everything that is shipped.

Writes LICENSES/ and THIRD_PARTY_NOTICES.txt into the program folder. Python
packages bring their own licence files; those of the native libraries are kept
in resources/licenses, copied from each project at the version in use.
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import sys
from importlib import metadata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.ocr.second_reading import MODEL_VERSION as SECOND_MODEL
from app.version import APP_COPYRIGHT, APP_NAME, APP_VERSION
from scripts.config import (
    APP_PACKAGES,
    LOCK,
    PDF_ENGINE_PACKAGES,
    PIPELINE_PACKAGES,
    ROOT,
)

TEXTS = ROOT / "resources" / "licenses"

# DLLs in the official Tesseract installer: file, project, licence, texts, source code.
# Versions come from the software bill of materials inside that installer.
NATIVE = (
    ("libtesseract-5.dll, tesseract.exe", "tesseract", "Apache-2.0", ("tesseract",), "https://github.com/tesseract-ocr/tesseract"),
    ("libleptonica-6.dll", "leptonica", "BSD-2-Clause", ("leptonica",), "https://github.com/DanBloomberg/leptonica"),
    ("libarchive-13.dll", "libarchive", "BSD-2-Clause", ("libarchive",), "https://github.com/libarchive/libarchive"),
    ("libb2-1.dll", "libb2", "CC0-1.0", ("libb2",), "https://github.com/BLAKE2/libb2"),
    ("libbrotlicommon.dll, libbrotlidec.dll", "brotli", "MIT", ("brotli",), "https://github.com/google/brotli"),
    ("libbz2-1.dll", "bzip2", "bzip2-1.0.6", ("bzip2",), "https://sourceware.org/bzip2/"),
    ("libc++.dll", "libc++-runtime", "Apache-2.0 WITH LLVM-exception", ("libc++",), "https://github.com/llvm/llvm-project"),
    ("libcurl-4.dll", "curl-winssl", "curl", ("curl",), "https://github.com/curl/curl"),
    ("libdeflate.dll", "libdeflate", "MIT", ("libdeflate",), "https://github.com/ebiggers/libdeflate"),
    ("libgif-7.dll", "giflib", "MIT", ("giflib",), "https://sourceforge.net/projects/giflib/"),
    ("libiconv-2.dll", "libiconv", "LGPL-2.1-or-later", ("LGPL-2.1-or-later",), "https://ftp.gnu.org/gnu/libiconv/"),
    ("libintl-8.dll", "gettext-runtime", "LGPL-2.1-or-later", ("LGPL-2.1-or-later",), "https://ftp.gnu.org/gnu/gettext/"),
    ("libidn2-0.dll", "libidn2", "LGPL-3.0-or-later OR GPL-2.0-or-later", ("LGPL-3.0-or-later", "GPL-2.0-or-later"), "https://ftp.gnu.org/gnu/libidn/"),
    ("libunistring-5.dll", "libunistring", "LGPL-3.0-or-later OR GPL-2.0-or-later", ("LGPL-3.0-or-later", "GPL-2.0-or-later"), "https://ftp.gnu.org/gnu/libunistring/"),
    ("libjpeg-8.dll", "libjpeg-turbo", "IJG AND BSD-3-Clause AND Zlib", ("libjpeg-turbo", "libjpeg-turbo-ijg"), "https://github.com/libjpeg-turbo/libjpeg-turbo"),
    ("libLerc.dll", "lerc", "Apache-2.0", ("lerc",), "https://github.com/Esri/lerc"),
    ("liblz4.dll", "lz4", "BSD-2-Clause", ("lz4",), "https://github.com/lz4/lz4"),
    ("liblzma-5.dll", "xz", "0BSD", ("xz-liblzma", "xz-0BSD"), "https://github.com/tukaani-project/xz"),
    ("libopenjp2-7.dll", "openjpeg2", "BSD-2-Clause", ("openjpeg",), "https://github.com/uclouvain/openjpeg"),
    ("libpng16-16.dll", "libpng", "libpng-2.0", ("libpng",), "https://github.com/pnggroup/libpng"),
    ("libpsl-5.dll", "libpsl", "MIT", ("libpsl",), "https://github.com/rockdaboot/libpsl"),
    ("libssh2-1.dll", "libssh2-wincng", "BSD-3-Clause", ("libssh2",), "https://github.com/libssh2/libssh2"),
    ("libtiff-6.dll", "libtiff", "libtiff", ("libtiff",), "https://gitlab.com/libtiff/libtiff"),
    ("libwebp-7.dll, libwebpmux-3.dll, libsharpyuv-0.dll", "libwebp", "BSD-3-Clause", ("libwebp",), "https://github.com/webmproject/libwebp"),
    ("libz-1.dll, zlib1.dll", "zlib", "Zlib", ("zlib",), "https://github.com/madler/zlib"),
    ("libzstd.dll", "zstd", "BSD-3-Clause", ("zstd",), "https://github.com/facebook/zstd"),
    ("(linked into the files above)", "crt", "ZPL-2.1 and others", ("mingw-w64-runtime",), "https://github.com/mingw-w64/mingw-w64"),
)  # fmt: skip

OBLIGATIONS = (
    ("AGPL-3.0", "PyMuPDF and MuPDF",
     "Whoever passes the program on must offer its complete source code under the same licence. That is why the whole "
     "of Bangla OCR Studio is published under the AGPL. Selling a closed version needs a commercial licence from "
     "Artifex Software."),
    ("LGPL", "Qt for Python (PySide6), Qt, fpdf2, img2pdf, libiconv, libintl, libidn2, libunistring",
     "These libraries stay separate files that can be replaced by a changed version. Their source code is available "
     "from the addresses below."),
    ("MPL-2.0", "OCRmyPDF, pikepdf, certifi",
     "Used without changes. Changed files would have to be published under the MPL."),
    ("Apache-2.0, MIT, BSD and similar", "Tesseract, the language models, pypdfium2 and most other parts",
     "Copyright notices and licence texts must be passed on. They are in the LICENSES folder."),
    ("OFL-1.1", "Noto Sans Bengali",
     "May be bundled and passed on, but not sold by itself. A changed version needs another name."),
    ("Microsoft Visual C++ runtime", "msvcp140*.dll, vcruntime140*.dll, concrt140.dll",
     "Microsoft allows these files to be passed on together with a program, unchanged."),
)  # fmt: skip


# Licences that allow the program to be passed on under the AGPL. A new library with
# any other licence stops the build until somebody has read it.
_ACCEPTED = re.compile(
    r"\b(MIT|MIT-0|MIT-CMU|BSD|0BSD|ISC|Apache|MPL|Mozilla Public License|PSF|Python Software Foundation|HPND|Zlib|"
    r"Unlicense|CC0|LGPL|LGPLv3|AGPL|AFFERO|GPLv3|GPL-3\.0)", re.IGNORECASE,
)  # fmt: skip


def check_licenses(rows: list[dict[str, str]]) -> None:
    unknown = [f"{row['name']}: {row['license']}" for row in rows if not _ACCEPTED.search(row["license"])]
    if unknown:
        raise SystemExit(f"The licences of these libraries must be checked by a person: {'; '.join(unknown)}")


def check_dlls(folder: Path) -> None:
    """Every program file from the Tesseract installer needs an entry in NATIVE."""
    known = {name.strip() for files, *_ in NATIVE for name in files.split(",")}
    unknown = sorted(path.name for path in folder.glob("*.*") if path.suffix in (".dll", ".exe") and path.name not in known)
    if unknown:
        raise SystemExit(f"Tesseract brings files whose licence is not recorded yet: {', '.join(unknown)}")


def _license_name(info: metadata.PackageMetadata) -> str:
    expression = info.get("License-Expression")
    if expression:
        return expression
    classifiers = [c.split(" :: ")[-1] for c in info.get_all("Classifier") or [] if c.startswith("License ::")]
    text = (info.get("License") or "").strip().splitlines()
    return (text[0][:80] if text and len(text[0]) < 90 else "") or "; ".join(classifiers) or "see licence file"


def _homepage(info: metadata.PackageMetadata) -> str:
    urls = dict(item.split(", ", 1) for item in info.get_all("Project-URL") or [] if ", " in item)
    lowered = {name.lower(): url for name, url in urls.items()}
    for name in ("source", "source code", "repository", "homepage", "home"):
        if name in lowered:
            return lowered[name]
    return info.get("Home-page") or f"https://pypi.org/project/{info['Name']}/"


def _python_packages(target: Path) -> list[dict[str, str]]:
    rows, where = [], {}
    for part, names in (("program", APP_PACKAGES), ("ocr-pipeline", PIPELINE_PACKAGES), ("pdf-engine", PDF_ENGINE_PACKAGES)):
        for name in names:
            where.setdefault(name, []).append(part)
    for name in sorted(where):
        package = metadata.distribution(name)
        info = package.metadata
        folder = target / "python" / f"{info['Name']}-{info['Version']}"
        files = [
            f for f in package.files or []
            if ".dist-info" in str(f) and re.search(r"licen[cs]e|copying|notice|authors", str(f), re.IGNORECASE)
            and "commercial" not in str(f).lower() and Path(str(f)).suffix.lower() not in (".py", ".pyc")
        ]  # fmt: skip
        for item in files:
            parts = Path(str(item)).parts
            inside = parts[parts.index("licenses") + 1 :] if "licenses" in parts else (parts[-1],)
            destination = folder.joinpath(*inside)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(package.locate_file(item), destination)
        for item in package.files or []:
            if str(item).endswith(".spdx.json") and "tools" not in str(item):
                folder.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(package.locate_file(item), folder / Path(str(item)).name)
        rows.append(
            {
                "name": info["Name"], "version": info["Version"], "license": _license_name(info),
                "component": ", ".join(where[name]), "source": _homepage(info),
                "texts": f"LICENSES/python/{folder.name}" if folder.exists() else "",
            }
        )  # fmt: skip
    return rows


def _native_versions() -> dict[str, str]:
    bill = ROOT / "build" / "tesseract-installer" / "doc" / "sbom.spdx.json"
    if not bill.exists():
        return {}
    packages = json.loads(bill.read_text(encoding="utf-8"))["packages"]
    return {
        p["name"].removeprefix("mingw-w64-clang-x86_64-"): str(p.get("versionInfo", "")).rsplit("-", 1)[0]
        for p in packages
    }


def _copy_text(name: str, target: Path) -> str:
    folder = "native" if (TEXTS / "native" / f"{name}.txt").exists() else "texts"
    destination = target / folder / f"{name}.txt"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(TEXTS / folder / f"{name}.txt", destination)
    return f"LICENSES/{folder}/{name}.txt"


def write_licenses(program: Path) -> None:
    target = program / "LICENSES"
    target.mkdir(parents=True, exist_ok=True)
    vendor = {item["id"]: item for item in json.loads(LOCK.read_text(encoding="utf-8"))["files"]}
    rows = _python_packages(target)
    check_licenses(rows)
    check_dlls(program / "components" / "tesseract")

    versions = _native_versions()
    bill = ROOT / "build" / "tesseract-installer" / "doc" / "sbom.spdx.json"
    if bill.exists():
        shutil.copyfile(bill, target / "native" / "tesseract-installer.spdx.json") if (target / "native").exists() else None
    for files, name, license_name, texts, source in NATIVE:
        paths = [_copy_text(text, target) for text in texts]
        rows.append(
            {
                "name": name.removesuffix("-winssl").removesuffix("-wincng"), "version": versions.get(name, ""),
                "license": license_name, "component": f"tesseract: {files}", "source": source, "texts": ", ".join(paths),
            }
        )  # fmt: skip
    if bill.exists():
        shutil.copyfile(bill, target / "native" / "tesseract-installer.spdx.json")

    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.exists():
        shutil.copyfile(python_license, target / "python" / "Python-LICENSE.txt")
    for text in ("AGPL-3.0-or-later", "GPL-3.0-or-later", "LGPL-3.0-or-later", "LGPL-2.1-or-later", "MPL-2.0", "Apache-2.0"):
        _copy_text(text, target)
    font_text = program / "components" / "fonts" / "OFL.txt"
    if font_text.exists():
        shutil.copyfile(font_text, target / "texts" / "OFL-1.1-NotoSansBengali.txt")
    qt = next((r for r in rows if r["name"].lower().startswith("pyside6")), None)
    runtime = target / "python" / f"pikepdf-{metadata.version('pikepdf')}" / "third-party-licenses" / "microsoft-visual-cpp-runtime.txt"
    others = [
        ("Python", vendor["python"]["version"], "PSF-2.0", "program", "https://github.com/python/cpython", "LICENSES/python/Python-LICENSE.txt"),
        ("python-build-standalone", vendor["python"]["version"].split("+")[-1], "MPL-2.0", "program", vendor["python"]["homepage"], "LICENSES/texts/MPL-2.0.txt"),
        ("Qt", qt["version"] if qt else "", "LGPL-3.0-only", "program", "https://download.qt.io/official_releases/qt/", "LICENSES/texts/LGPL-3.0-or-later.txt, https://doc.qt.io/qt-6/licenses-used-in-qt.html"),
        ("Microsoft Visual C++ runtime", "14", "Microsoft redistributable", "program", "https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist", runtime.relative_to(program).as_posix() if runtime.exists() else ""),
        ("PyInstaller bootloader", metadata.version("pyinstaller"), "GPL-2.0-or-later WITH Bootloader-exception", "program", "https://github.com/pyinstaller/pyinstaller", _copy_text("pyinstaller", target)),
        ("tessdata_best: Bengali, English, page direction", vendor["tessdata-ben"]["version"], "Apache-2.0", "language models", vendor["tessdata-ben"]["homepage"], _copy_text("tessdata_best", target)),
        ("Second Bengali model and word lists", SECOND_MODEL, "Apache-2.0", "program", "https://github.com/tesseract-ocr/langdata_lstm", _copy_text("tessdata_best", target)),
        ("Noto Sans Bengali", vendor["font-bengali"]["version"], "OFL-1.1", "fonts", vendor["font-bengali"]["homepage"], "LICENSES/texts/OFL-1.1-NotoSansBengali.txt"),
        ("Inno Setup (setup program only)", vendor["innosetup"]["version"], "Inno Setup License", "installer", vendor["innosetup"]["homepage"], _copy_text("innosetup", target)),
    ]  # fmt: skip
    rows += [dict(zip(("name", "version", "license", "component", "source", "texts"), row)) for row in others]
    rows.sort(key=lambda row: row["name"].lower())

    with (target / "inventory.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, ["name", "version", "license", "component", "source", "texts"])
        writer.writeheader()
        writer.writerows(rows)
    missing = [row["name"] for row in rows if not row["texts"]]
    if missing:
        raise SystemExit(f"No licence text was found for: {', '.join(missing)}")
    notices = _notices(rows)
    (program / "THIRD_PARTY_NOTICES.txt").write_text(notices, encoding="utf-8", newline="\r\n")
    (ROOT / "THIRD_PARTY_NOTICES.txt").write_text(notices, encoding="utf-8", newline="\n")
    shutil.rmtree(ROOT / "LICENSES", ignore_errors=True)
    shutil.copytree(target, ROOT / "LICENSES")


def _notices(rows: list[dict[str, str]]) -> str:
    line = "=" * 78
    parts = [
        f"{APP_NAME} {APP_VERSION}: third-party notices", line, "",
        f"{APP_COPYRIGHT}. Licensed under the GNU Affero General Public",
        "License, version 3 or later. See LICENSE.txt.", "",
        "The program contains the software listed here. Each part keeps its own licence;",
        "the full texts are in the LICENSES folder, and LICENSES/inventory.csv has the",
        "same list as a table.", "",
        "Ghostscript is not included and is not needed. Pages are drawn with pypdfium2.", "",
        "What the licences ask for", "-" * 78, "",
    ]  # fmt: skip
    for family, members, duty in OBLIGATIONS:
        parts += [family, f"  Used by: {members}", *_wrap(duty), ""]
    parts += ["Included software", "-" * 78, ""]
    for row in rows:
        title = f"{row['name']} {row['version']}".strip()
        parts += [
            title, f"  Licence: {row['license']}", f"  Part of: {row['component']}", f"  Source:  {row['source']}",
            f"  Text:    {row['texts']}", "",
        ]  # fmt: skip
    return "\n".join(parts)


def _wrap(text: str, width: int = 74) -> list[str]:
    import textwrap

    return [f"  {row}" for row in textwrap.wrap(text, width)]
