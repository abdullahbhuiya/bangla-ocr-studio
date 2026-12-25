"""What goes into each part of the program. Used by every build step."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DOWNLOADS = ROOT / "vendor" / "downloads"
LOCK = ROOT / "vendor-lock.json"
REQUIREMENTS = ROOT / "requirements.lock"
BUILD = ROOT / "build"
STAGE = BUILD / "stage"
FROZEN = BUILD / "frozen"
DIST = ROOT / "dist"
PROGRAM = DIST / "BanglaOCRStudio"

SOURCES = ROOT / "scripts" / "sources.json"  # files that do not come from PyPI
PART_VERSIONS = ROOT / "scripts" / "part_versions.json"  # parts that consist of several projects

# Each part of the program is what these packages need, according to requirements.lock.
ROOTS = {
    "program": ("pyside6-essentials", "cryptography", "certifi", "packaging"),  # frozen into the program file
    "ocr-pipeline": ("ocrmypdf", "python-docx"),  # these two are ordinary folders, so each can be replaced on its own
    "pdf-engine": ("pypdfium2", "pymupdf"),
}


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def lock_blocks(text: str) -> dict[str, str]:
    """The entry of every package in a lock file, with its checksums."""
    blocks = re.split(r"\n(?=[A-Za-z0-9])", text.strip("\n"))
    return {canonical(block.split("==")[0].strip()): block.strip("\n") for block in blocks if "==" in block}


def block_version(block: str) -> str:
    return re.match(r"[A-Za-z0-9._-]+==([^\s\\]+)", block).group(1)  # type: ignore[union-attr]


def _needed_by(block: str) -> set[str]:
    comment = block.split("# via", 1)[1] if "# via" in block else ""
    return {canonical(line.strip(" #")) for line in comment.splitlines() if line.strip(" #") and "-r " not in line}


def package_groups(text: str) -> dict[str, tuple[str, ...]]:
    """Which packages belong to which part. A package can belong to several."""
    blocks = lock_blocks(text)
    groups = {}
    for part, roots in ROOTS.items():
        found = {name for name in roots if name in blocks}
        while True:
            more = {name for name, block in blocks.items() if name not in found and _needed_by(block) & found}
            if not more:
                break
            found |= more
        groups[part] = found
    groups["ocr-pipeline"] -= groups["pdf-engine"]
    groups["build tools"] = set(blocks) - set().union(*groups.values())
    return {part: tuple(sorted(names)) for part, names in groups.items()}


_GROUPS = package_groups(REQUIREMENTS.read_text(encoding="utf-8"))
APP_PACKAGES = _GROUPS["program"]
PIPELINE_PACKAGES = _GROUPS["ocr-pipeline"]
PDF_ENGINE_PACKAGES = _GROUPS["pdf-engine"]
BUILD_PACKAGES = _GROUPS["build tools"]

# Import names of the packages that must not be frozen into the program.
EXTERNAL_MODULES = (
    "ocrmypdf", "pikepdf", "PIL", "pdfminer", "img2pdf", "fpdf", "fontTools", "uharfbuzz", "lxml", "docx",
    "pydantic", "pydantic_core", "annotated_types", "typing_inspection", "typing_extensions", "pluggy", "rich",
    "markdown_it", "mdurl", "pygments", "charset_normalizer", "jsonschema", "jsonschema_specifications",
    "referencing", "rpds", "attr", "attrs", "pymupdf", "fitz", "pypdfium2", "pypdfium2_raw", "numpy",
)  # fmt: skip

UNUSED_STDLIB = (
    "antigravity", "ensurepip", "idlelib", "lib2to3", "pydoc_data", "test", "this", "tkinter", "turtle",
    "turtledemo", "venv", "_tkinter", "__phello__",
)  # fmt: skip


def locked_versions() -> dict[str, str]:
    blocks = lock_blocks(REQUIREMENTS.read_text(encoding="utf-8"))
    return {name: block_version(block) for name, block in blocks.items()}


def lock_for(packages: tuple[str, ...]) -> str:
    """The part of requirements.lock that covers some packages, with its checksums."""
    blocks = lock_blocks(REQUIREMENTS.read_text(encoding="utf-8"))
    missing = {canonical(name) for name in packages} - set(blocks)
    if missing:
        raise SystemExit(f"requirements.lock does not cover {missing}")
    return "\n".join(blocks[canonical(name)] for name in packages) + "\n"


def standard_library() -> list[str]:
    """Every standard module, so that an updated component can use any of them."""
    import importlib.util
    import pkgutil

    found = []
    for name in sorted(sys.stdlib_module_names):
        if name in UNUSED_STDLIB or name.startswith("_pyrepl"):
            continue
        try:
            spec = importlib.util.find_spec(name)
        except (ImportError, ValueError):
            continue
        if spec is None:
            continue
        found.append(name)
        if spec.submodule_search_locations:
            for module in pkgutil.walk_packages(list(spec.submodule_search_locations), f"{name}."):
                if ".test" not in module.name and "__main__" not in module.name:
                    found.append(module.name)
    return found


def version_file(target: Path, description: str, filename: str) -> str:
    """Windows version information for an executable."""
    from app.version import APP_COPYRIGHT, APP_NAME, APP_PUBLISHER, APP_VERSION

    numbers = [int(part) for part in re.findall(r"\d+", APP_VERSION)[:3]] + [0, 0, 0, 0]
    numbers = numbers[:4]
    strings = {
        "CompanyName": APP_PUBLISHER,
        "FileDescription": description,
        "FileVersion": APP_VERSION,
        "InternalName": filename.removesuffix(".exe"),
        "LegalCopyright": APP_COPYRIGHT,
        "OriginalFilename": filename,
        "ProductName": APP_NAME,
        "ProductVersion": APP_VERSION,
    }
    entries = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in strings.items())
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f"VSVersionInfo(ffi=FixedFileInfo(filevers={tuple(numbers)}, prodvers={tuple(numbers)}, mask=0x3f, flags=0x0, "
        "OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)), kids=[StringFileInfo([StringTable('040904B0', "
        f"[{entries}])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])\n",
        encoding="utf-8",
    )
    return str(target)
