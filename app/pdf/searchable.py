"""Create the searchable PDF with OCRmyPDF, page group by page group.

Pages that need the same treatment are processed together. When only some
pages need work, those are copied out, processed, and put back into the
original file, so its bookmarks, tags, links and forms stay as they were.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import ocrmypdf
import pikepdf
from ocrmypdf import exceptions as ocr_errors
from pikepdf import Name

from app.core import errors
from app.core.jobs import OcrOptions
from app.ocr import engine_plugin
from app.ocr.hocr import HocrPage
from app.paths import layout
from app.pdf.inspect import Action, DocumentPlan

log = logging.getLogger("app.pdf")

PLUGIN = "app.ocr.engine_plugin"
_MODE = {Action.READ: "skip", Action.READ_AROUND: "redo", Action.REDRAW: "force"}
_NEXT_MODE = {"skip": "redo", "redo": "force"}


@dataclass(frozen=True, slots=True)
class _Group:
    mode: str
    straighten: bool
    pages: tuple[int, ...]


@dataclass(slots=True)
class SearchableResult:
    pages: dict[int, HocrPage]
    failed: dict[int, str]


@dataclass(slots=True)
class Hooks:
    on_page: Callable[[int, str], None]
    check_cancelled: Callable[[], None]


def _groups(plan: DocumentPlan, options: OcrOptions) -> list[_Group]:
    found: dict[tuple[str, bool], list[int]] = {}
    for page in plan.to_read:
        mode = _MODE[page.action]
        straighten = bool(options.straighten and page.tilt and mode != "redo")
        found.setdefault((mode, straighten), []).append(page.number)
    return [_Group(mode, straighten, tuple(pages)) for (mode, straighten), pages in found.items()]


def _translate(exc: Exception) -> Exception:
    if isinstance(exc, errors.Cancelled | errors.OcrStudioError):
        return exc
    if isinstance(exc, ocr_errors.EncryptedPdfError | pikepdf.PasswordError):
        return errors.ProtectedPdf()
    if isinstance(exc, ocr_errors.InputFileError | pikepdf.PdfError):
        text = str(exc)
        return errors.FormPdf(text) if "xfa" in text.lower() else errors.DamagedFile(text)
    if isinstance(exc, ocr_errors.MissingDependencyError):
        return errors.EngineFailed(str(exc))
    if isinstance(exc, OSError) and getattr(exc, "errno", None) == 28:
        return errors.DiskFull()
    return errors.EngineFailed(f"{type(exc).__name__}: {exc}")


def _run(source: Path, target: Path, group: _Group, options: OcrOptions, hooks: Hooks) -> engine_plugin.Session:
    """One OCRmyPDF run over every page of ``source``."""
    session = engine_plugin.Session(
        page_numbers=list(group.pages),
        enhance=options.enhance,
        layout=layout() if options.read_twice else None,
        on_page=hooks.on_page,
        check_cancelled=hooks.check_cancelled,
    )
    settings: dict[str, Any] = {
        "mode": group.mode,
        "language": options.languages,
        "output_type": "pdf",
        # The default renderer breaks Bengali words apart in the text layer.
        "pdf_renderer": "sandwich",
        "rasterizer": "pypdfium",
        "optimize": 0,
        "progress_bar": True,
        "use_threads": True,
        "jobs": options.parallel_pages or None,
        "rotate_pages": options.auto_rotate,
        "rotate_pages_threshold": 8.0,
        "deskew": group.straighten,
        "tesseract_oem": 1,
        "tesseract_config": ["hocr"],
        "tesseract_timeout": float(options.page_timeout),
        "tesseract_non_ocr_timeout": 180.0,
        "tagged_pdf_mode": "ignore",
        "invalidate_digital_signatures": True,
        "max_image_mpixels": 400,
        "plugins": [PLUGIN],
    }
    engine_plugin.SESSION = session
    try:
        code = ocrmypdf.ocr(source, target, **settings)
    except Exception as exc:
        hooks.check_cancelled()
        raise _translate(exc) from exc
    finally:
        engine_plugin.SESSION = None
    if code != ocrmypdf.ExitCode.ok or not target.exists():
        raise errors.EngineFailed(f"OCRmyPDF ended with {code!r}")
    return session


def _copy_pages(source: Path, target: Path, group: _Group) -> None:
    with pikepdf.open(source) as original, pikepdf.new() as subset:
        for number in group.pages:
            subset.pages.append(original.pages[number - 1])
        for page in subset.pages:
            if group.mode != "force" and "/Annots" in page:
                del page.Annots  # links and form fields stay in the original page
        subset.save(target)


def _put_back(document: pikepdf.Pdf, processed: Path, group: _Group) -> None:
    keep = (Name.Parent, Name.StructParents, Name.Annots, Name.Tabs, Name.AA)
    with pikepdf.open(processed) as done:
        for index, number in enumerate(group.pages):
            document.pages.append(done.pages[index])
            document.pages[number - 1].emplace(
                document.pages[-1], retain=keep if group.mode != "force" else (Name.Parent,)
            )
            del document.pages[-1]


def make_searchable(
    source: Path, target: Path, plan: DocumentPlan, options: OcrOptions, work: Path, hooks: Hooks
) -> SearchableResult:
    """Write a searchable copy of ``source`` and return what was recognised."""
    result = SearchableResult({}, {})
    queue = _groups(plan, options)
    if not queue:
        shutil.copyfile(source, target)
        return result

    everything = len(queue) == 1 and len(queue[0].pages) == len(plan.pages)
    finished: list[tuple[Path, _Group]] = []
    step = 0
    while queue:
        group = queue.pop(0)
        step += 1
        given, made = work / f"group{step}_in.pdf", work / f"group{step}_out.pdf"
        if everything:
            given = source
        else:
            _copy_pages(source, given, group)
        session = _run(given, made, group, options, hooks)
        result.pages.update(session.pages)
        result.failed.update(session.failed)
        finished.append((made, group))

        # OCRmyPDF skips a page when it finds text we did not, such as spaces
        # outside the visible area. Those pages go through a firmer mode.
        missed = tuple(n for n in group.pages if n not in session.pages and n not in session.failed)
        if missed and group.mode in _NEXT_MODE:
            log.info("Pages %s were skipped in %s mode and will be retried", missed, group.mode)
            queue.append(_Group(_NEXT_MODE[group.mode], False, missed))
            everything = False
        elif missed:
            result.failed.update(dict.fromkeys(missed, "skipped"))

    if len(finished) == 1 and len(finished[0][1].pages) == len(plan.pages):
        shutil.move(finished[0][0], target)
        return result
    with pikepdf.open(source) as document:
        for made, group in finished:
            _put_back(document, made, group)
        document.save(target, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return result
