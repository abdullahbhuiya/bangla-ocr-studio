"""Process one document from start to finished files."""

from __future__ import annotations

import errno
import logging
import os
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.core import errors
from app.core.bengali import TextProblem
from app.core.jobs import DocumentResult, OcrOptions, is_image, is_supported
from app.core.models import DocumentContent, PageContent, PageSource
from app.core.naming import move_into_place, output_names
from app.core.workspace import work_root
from app.exporters.structure import mark_headings
from app.ocr.tesseract import installed_languages
from app.paths import IS_WINDOWS, Layout
from app.pdf import extract, inspect
from app.pdf.images import image_to_pdf
from app.pdf.inspect import Action, DocumentPlan
from app.pdf.searchable import Hooks, make_searchable

log = logging.getLogger("app.pipeline")

Report = Callable[..., None]


class CancelToken:
    """Shared between the thread that works and the one that listens."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self.commit = threading.Lock()  # held while finished files are renamed

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise errors.Cancelled()


def total_memory_gb() -> float:
    if IS_WINDOWS:
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong)
                for name in ("total", "free", "page_total", "page_free", "virtual", "virtual_free", "extended")
            ]

        status = Status()
        status.length = ctypes.sizeof(Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.total / 2**30
        return 4.0
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30


def parallel_pages(requested: int) -> int:
    """One page per core, but leave memory for the rest of the computer."""
    limit = max(1, min(os.cpu_count() or 1, int(total_memory_gb() - 1)))
    return min(requested, limit) if requested > 0 else limit


class DocumentJob:
    def __init__(
        self, source: Path, options: OcrOptions, layout: Layout, report: Report, cancel: CancelToken | None = None
    ) -> None:
        self.source = source
        self.options = options
        self.layout = layout
        self.report = report
        self.cancel = cancel or CancelToken()
        self.result = DocumentResult(str(source))
        self.partial_files: list[Path] = []

    # -- steps -------------------------------------------------------------

    def run(self) -> DocumentResult:
        started = time.monotonic()
        self._check_input()
        work = work_root(self.layout) / uuid.uuid4().hex[:12]
        work.mkdir(parents=True)
        try:
            pdf = self._as_pdf(work)
            plan = self._inspect(pdf)
            finished_pdf = work / "searchable.pdf"
            recognised = self._read_pages(pdf, finished_pdf, plan, work)
            self.report("stage", stage="saving")
            document = self._collect(pdf, plan, recognised)
            made = self._export(document, finished_pdf, work)
            self._commit(made)
        except errors.Cancelled:
            raise
        except OSError as exc:
            raise self._explain(exc) from exc
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.result.seconds = round(time.monotonic() - started, 2)
        return self.result

    def _check_input(self) -> None:
        self.options.validate()
        if not self.source.is_file():
            raise errors.FileMissing(name=self.source.name)
        if not is_supported(self.source):
            raise errors.UnsupportedFile(name=self.source.name)
        missing = sorted(set(self.options.languages) - set(installed_languages(self.layout)))
        if missing:
            raise errors.LanguageMissing(languages=", ".join(missing))

    def _as_pdf(self, work: Path) -> Path:
        self.report("stage", stage="checking")
        pdf = work / "source.pdf"
        if is_image(self.source):
            image_to_pdf(self.source, pdf)
        else:
            shutil.copyfile(self.source, pdf)  # the original is never opened for writing
        return pdf

    def _inspect(self, pdf: Path) -> DocumentPlan:
        def progress(number: int, total: int) -> None:
            self.cancel.check()
            if number == 1 or number % 25 == 0:
                self.report("checking", page=number, total=total)

        image = is_image(self.source)
        plan = inspect.plan_document(
            pdf, force=self.options.mode == "force", straighten=self.options.straighten, on_page=progress
        )
        if image:  # there is no stored text to lose, so keep the pixels in either mode
            for page in plan.pages:
                page.action = Action.READ
        to_read = plan.to_read
        self.result.pages = len(plan.pages)
        self.result.pages_kept = sum(page.action is Action.KEEP for page in plan.pages)
        self.report("plan", pages=len(plan.pages), to_read=len(to_read), kept=self.result.pages_kept)
        self._explain_plan(plan, image)
        return plan

    def _explain_plan(self, plan: DocumentPlan, image: bool) -> None:
        for problem in (TextProblem.LEGACY_FONT, TextProblem.BROKEN_ORDER, TextProblem.UNMAPPED, TextProblem.GARBLED):
            pages = [page.number for page in plan.pages if page.problem is problem]
            if pages:
                self._notice(f"notice.{problem.value}", pages=_ranges(pages))
        if image:
            return
        if self.options.mode == "force":
            self._notice("notice.force_tagged" if plan.tagged else "notice.force", level="warning")
        elif not plan.to_read and plan.pages:
            self._notice("notice.all_text")
        if plan.signed and plan.to_read:
            self._notice("notice.signature", level="warning")

    def _notice(self, code: str, level: str = "info", **params: Any) -> None:
        self.report("notice", code=code, level=level, params=params)
        if level == "warning":
            self.result.warnings.append(code)

    def _read_pages(self, pdf: Path, target: Path, plan: DocumentPlan, work: Path) -> dict[int, PageContent]:
        total, finished = len(plan.to_read), set[int]()
        if total:
            self.report("stage", stage="reading")
        lock = threading.Lock()

        def on_page(number: int, state: str) -> None:
            with lock:
                if state != "started":
                    finished.add(number)
                self.report("page", page=number, state=state, done=len(finished), total=total)

        options = OcrOptions.from_dict(self.options.to_dict())
        options.parallel_pages = parallel_pages(self.options.parallel_pages)
        outcome = make_searchable(pdf, target, plan, options, work, Hooks(on_page, self.cancel.check))
        self.cancel.check()
        self._verify_pdf(target, len(plan.pages))
        self.result.pages_read = len(outcome.pages)
        self.result.pages_failed = sorted(outcome.failed)
        if outcome.failed:
            self._notice("notice.pages_failed", level="warning", pages=_ranges(sorted(outcome.failed)))
        return {number: page.content for number, page in outcome.pages.items()}

    @staticmethod
    def _verify_pdf(path: Path, pages: int) -> None:
        try:
            found = inspect.count_pages(path)
        except errors.OcrStudioError as exc:
            raise errors.EngineFailed(f"The finished PDF could not be opened: {exc}") from exc
        if found != pages:
            raise errors.EngineFailed(f"The finished PDF has {found} pages instead of {pages}.")

    def _collect(self, pdf: Path, plan: DocumentPlan, recognised: dict[int, PageContent]) -> DocumentContent:
        """Put recognised and existing text together in page order."""
        document = DocumentContent(plan.title or self.source.stem)
        with inspect.open_pdf(pdf) as source:
            for page in plan.pages:
                self.cancel.check()
                content = recognised.get(page.number)
                if content is None:
                    if page.action is Action.KEEP:
                        content = extract.extract_page(source[page.number - 1])
                    else:
                        content = PageContent(page.number, PageSource.BLANK)
                elif page.action is Action.READ_AROUND and page.printed_text:
                    content = extract.merge_scan_and_text(content, extract.extract_page(source[page.number - 1]))
                document.pages.append(content)
        mark_headings(document)
        scored = [
            (page.confidence, len(page.text)) for page in document.pages if page.confidence is not None and page.text
        ]
        weight = sum(count for _, count in scored)
        self.result.confidence = round(sum(c * n for c, n in scored) / weight, 1) if weight else None
        self.result.characters = document.character_count
        if self.result.pages_read and not document.character_count:
            self._notice("notice.no_text", level="warning")
        elif self.result.confidence is not None and self.result.confidence < 60:
            self._notice("notice.low_confidence", level="warning", value=round(self.result.confidence))
        return document

    def _export(self, document: DocumentContent, searchable: Path, work: Path) -> dict[str, Path]:
        options, made = self.options, {}
        for kind in options.formats:
            self.cancel.check()
            target = work / f"result.{kind}"
            if kind == "pdf":
                target = searchable
            elif kind == "txt":
                from app.exporters.text import write_text

                write_text(
                    document,
                    target,
                    page_markers=options.page_markers,
                    join_lines=options.join_lines,
                    bom=options.txt_bom,
                )
            elif kind == "md":
                from app.exporters.markdown import write_markdown

                write_markdown(document, target)
            elif kind == "docx":
                from app.exporters.word import write_docx

                write_docx(document, target, font=options.docx_font, size=options.docx_size)
            made[kind] = target
        return made

    def _commit(self, made: dict[str, Path]) -> None:
        """Copy the results next to their destination, then rename them all at once."""
        folder = Path(self.options.output_dir) if self.options.output_dir else self.source.parent
        token = uuid.uuid4().hex[:8]
        try:
            folder.mkdir(parents=True, exist_ok=True)
            staged = {}
            for kind, path in made.items():
                self.cancel.check()
                part = folder / f"~{token}.{kind}.part"
                self.partial_files.append(part)
                shutil.copyfile(path, part)
                staged[kind] = part
            with self.cancel.commit:
                self.cancel.check()
                self.result.outputs = {kind: str(path) for kind, path in self._rename(folder, staged).items()}
        except OSError as exc:
            raise self._explain(exc, writing=True) from exc
        finally:
            for part in self.partial_files:
                part.unlink(missing_ok=True)
            self.partial_files.clear()

    def _rename(self, folder: Path, staged: dict[str, Path]) -> dict[str, Path]:
        attempt = 1
        while True:
            names, attempt = output_names(folder, self.source.stem, list(staged), attempt)
            moved: list[tuple[Path, Path]] = []
            try:
                for kind, target in names.items():
                    move_into_place(staged[kind], target)
                    moved.append((staged[kind], target))
                return names
            except FileExistsError:  # another program took the name in the meantime
                for part, target in moved:
                    os.rename(target, part)
                attempt += 1

    @staticmethod
    def _explain(exc: OSError, writing: bool = False) -> Exception:
        if exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) == 112:
            return errors.DiskFull()
        if writing or isinstance(exc, PermissionError):
            return errors.OutputNotWritable(str(exc), folder=str(exc.filename or ""))
        return errors.EngineFailed(f"{type(exc).__name__}: {exc}")


def _ranges(pages: list[int]) -> str:
    """Write page numbers as 1-3, 7."""
    parts: list[list[int]] = []
    for page in pages:
        if parts and page == parts[-1][1] + 1:
            parts[-1][1] = page
        else:
            parts.append([page, page])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in parts)
