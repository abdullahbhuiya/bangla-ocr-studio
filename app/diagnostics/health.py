"""Find out whether every bundled part is present and works."""

from __future__ import annotations

import logging
import tempfile
from importlib import metadata
from pathlib import Path
from typing import Any

from app.core import errors
from app.paths import Layout, resources_dir

log = logging.getLogger("app.health")

PIPELINE_PACKAGES = ("ocrmypdf", "pikepdf", "pillow", "pdfminer.six", "img2pdf", "lxml", "python-docx")
ENGINE_PACKAGES = ("pypdfium2", "pymupdf")


def package_versions(names: tuple[str, ...]) -> dict[str, str | None]:
    found: dict[str, str | None] = {}
    for name in names:
        try:
            found[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            found[name] = None
    return found


def _check(report: dict[str, Any], name: str, action: Any) -> None:
    try:
        report["checks"][name] = {"ok": True, "detail": action()}
    except Exception as exc:
        log.error("Health check %s failed", name, exc_info=True)
        report["checks"][name] = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}


def _load_pipeline() -> str:
    import docx  # noqa: F401
    import img2pdf  # noqa: F401
    import ocrmypdf
    import pikepdf

    from app.ocr import engine_plugin  # noqa: F401

    return f"OCRmyPDF {ocrmypdf.__version__}, pikepdf {pikepdf.__version__}"


def _load_pdf_engine() -> str:
    import pymupdf
    import pypdfium2

    return f"PyMuPDF {pymupdf.VersionBind}, pypdfium2 {pypdfium2.PYPDFIUM_INFO}"


def _recognise(layout: Layout) -> str:
    """Read a small Bengali and English picture and compare the words."""
    from app.core.jobs import OcrOptions
    from app.workers.pipeline import DocumentJob

    sample = resources_dir() / "samples" / "health.png"
    expected = (resources_dir() / "samples" / "health.txt").read_text(encoding="utf-8").split()
    with tempfile.TemporaryDirectory(prefix="bos-health-") as folder:
        options = OcrOptions(formats=["pdf", "txt"], output_dir=folder, page_markers=False)
        result = DocumentJob(sample, options, layout, lambda event, **data: None).run()
        text = Path(result.outputs["txt"]).read_text(encoding="utf-8")

        import pymupdf

        with pymupdf.open(result.outputs["pdf"]) as pdf:
            layer = pdf[0].get_text()
    for place, content in (("text", text), ("PDF text layer", layer)):
        found = set(content.split())
        hits = sum(word in found for word in expected)
        if hits < 0.8 * len(expected):
            raise errors.EngineFailed(f"Only {hits} of {len(expected)} test words were found in the {place}.")
    return f"{len(expected)} test words"


def health_report(layout: Layout, *, recognise: bool = True) -> dict[str, Any]:
    """Check every component. ``ok`` is true only if all checks passed."""
    from app.ocr import tesseract

    report: dict[str, Any] = {"checks": {}, "versions": {}, "paths": {}}

    def check_tesseract() -> str:
        info = tesseract.describe(layout)
        report["versions"]["tesseract"] = info.version
        report["languages"] = list(info.languages)
        return info.version

    def check_language(code: str) -> str:
        if code not in report.get("languages", tesseract.installed_languages(layout)):
            raise errors.LanguageMissing(languages=code)
        return "installed"

    def check_second_model() -> str:
        from app.ocr import second_reading

        if not second_reading.available():
            raise errors.LanguageMissing(languages=second_reading.MODEL)
        return second_reading.MODEL_VERSION

    _check(report, "tesseract", check_tesseract)
    for code in ("ben", "eng", "osd"):
        _check(report, f"language_{code}", lambda code=code: check_language(code))
    _check(report, "second_model", check_second_model)
    _check(report, "ocr_pipeline", _load_pipeline)
    _check(report, "pdf_engine", _load_pdf_engine)
    report["versions"]["packages"] = package_versions(PIPELINE_PACKAGES + ENGINE_PACKAGES)
    report["paths"] = {
        "application": str(layout.app_dir),
        "tesseract": str(layout.tesseract_exe),
        "language_models": str(layout.tessdata_dir),
        "ocr_pipeline": str(layout.pipeline_dir),
        "pdf_engine": str(layout.pdf_engine_dir),
        "fonts": str(layout.fonts_dir),
        "settings": str(layout.config_dir),
        "logs": str(layout.logs_dir),
    }
    if recognise and all(check["ok"] for check in report["checks"].values()):
        _check(report, "recognition", lambda: _recognise(layout))
    report["ok"] = all(check["ok"] for check in report["checks"].values())
    return report
