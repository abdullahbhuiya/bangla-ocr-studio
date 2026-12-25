"""Process the bundled samples and check every output, on the installed program.

This is the acceptance test for a computer on which nothing else is installed.
It writes ``report.json`` for tools and ``report.html`` for people.
"""

from __future__ import annotations

import html
import json
import re
import shutil
import socket
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app.core.bengali import normalize
from app.core.jobs import OcrOptions
from app.core.models import join_lines
from app.paths import IS_FROZEN, Layout, resources_dir, system_name
from app.version import APP_NAME, APP_VERSION

LIMIT = 0.05  # highest accepted share of wrong characters


def _plain(text: str) -> str:
    text = text.replace("\r\n", "\n")
    text = re.sub(r"^--- পৃষ্ঠা .* ---$", " ", text.lstrip("\ufeff"), flags=re.MULTILINE)
    return re.sub(r"\s+", " ", normalize(text)).strip()


def error_rate(expected: str, found: str) -> float:
    previous = list(range(len(found) + 1))
    for i, a in enumerate(expected, 1):
        current = [i]
        for j, b in enumerate(found, 1):
            current.append(min(previous[j] + 1, current[-1] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1] / max(1, len(expected))


def internet_available() -> bool:
    try:
        socket.create_connection(("www.microsoft.com", 443), timeout=4).close()
        return True
    except OSError:
        return False


class SelfTest:
    def __init__(self, layout: Layout, folder: Path) -> None:
        self.layout = layout
        self.folder = folder
        self.checks: list[dict[str, Any]] = []

    def check(self, name: str, passed: bool, detail: str = "") -> None:
        self.checks.append({"name": name, "passed": bool(passed), "detail": detail})
        print(f"{'PASS' if passed else 'FAIL'}  {name}  {detail}".rstrip(), flush=True)

    def guarded(self, name: str, action: Any) -> None:
        try:
            action()
        except Exception as exc:
            self.check(name, False, f"{type(exc).__name__}: {exc}")

    def run(self) -> bool:
        started = time.monotonic()
        self.folder.mkdir(parents=True, exist_ok=True)
        environment = {
            "application": f"{APP_NAME} {APP_VERSION}",
            "installed_program": IS_FROZEN,
            "windows": system_name(),
            "internet": "connected" if internet_available() else "disconnected",
            "python_on_path": shutil.which("python") or shutil.which("py") or "not found",
            "tesseract_on_path": shutil.which("tesseract", path=self._original_path()) or "not found",
            "program_folder": str(self.layout.app_dir),
        }
        self.guarded("Components", self._components)
        for name, kept in (("scan.pdf", 0), ("photo.jpg", 0), ("mixed.pdf", 1)):
            self.guarded(name, lambda name=name, kept=kept: self._document(name, kept))
        passed = bool(self.checks) and all(check["passed"] for check in self.checks)
        report = {
            "passed": passed,
            "time": datetime.now().isoformat(timespec="seconds"),
            "seconds": round(time.monotonic() - started, 1),
            "environment": environment,
            "checks": self.checks,
        }
        (self.folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (self.folder / "report.html").write_text(_page(report), encoding="utf-8")
        print(f"{'PASSED' if passed else 'FAILED'}  {self.folder / 'report.html'}", flush=True)
        return passed

    @staticmethod
    def _original_path() -> str:
        """PATH as Windows stores it, because this process replaced its own copy."""
        if sys.platform != "win32":
            return ""
        import winreg

        found = []
        for root, key in (
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
            (winreg.HKEY_CURRENT_USER, "Environment"),
        ):
            try:
                with winreg.OpenKey(root, key) as handle:
                    found.append(winreg.ExpandEnvironmentStrings(winreg.QueryValueEx(handle, "Path")[0]))
            except OSError:
                pass
        return ";".join(found)

    def _components(self) -> None:
        from app.diagnostics.health import health_report

        for name, result in health_report(self.layout, recognise=False)["checks"].items():
            self.check(f"Component {name}", result["ok"], str(result["detail"]))

    def _document(self, name: str, kept: int) -> None:
        from app.workers.pipeline import DocumentJob

        samples = resources_dir() / "samples"
        source = self.folder / "নমুনা" / name  # a Bengali folder name is part of the test
        source.parent.mkdir(exist_ok=True)
        shutil.copyfile(samples / name, source)
        before = source.read_bytes()
        expected = (samples / f"{Path(name).stem}.txt").read_text(encoding="utf-8")
        headings = [normalize(line[2:]) for line in expected.splitlines() if line.startswith("# ")]
        expected = _plain(re.sub(r"^# ", "", expected, flags=re.MULTILINE))

        options = OcrOptions(output_dir=str(self.folder / "results"))
        result = DocumentJob(source, options, self.layout, lambda event, **data: None).run()
        self.check(f"{name}: all four formats", set(result.outputs) == {"pdf", "txt", "md", "docx"})
        self.check(f"{name}: digital pages kept", result.pages_kept == kept, f"{result.pages_kept} of {result.pages}")
        self.check(f"{name}: original unchanged", source.read_bytes() == before)

        text = _plain(Path(result.outputs["txt"]).read_bytes().decode("utf-8"))
        rate = error_rate(expected, text)
        self.check(f"{name}: text file is Unicode and correct", rate <= LIMIT, f"{rate:.2%} wrong characters")

        self._searchable_pdf(name, Path(result.outputs["pdf"]), text, headings, result.pages)
        markdown = Path(result.outputs["md"]).read_text(encoding="utf-8")
        found = [line.lstrip("# ") for line in markdown.splitlines() if line.startswith("#")]
        self.check(f"{name}: Markdown headings", all(h in found for h in headings), "; ".join(found))
        self._word(name, Path(result.outputs["docx"]), text)

    def _searchable_pdf(self, name: str, path: Path, text: str, headings: list[str], pages: int) -> None:
        import pymupdf
        import pypdfium2

        with pymupdf.open(path) as pdf:
            layer = _plain(" ".join(page.get_text() for page in pdf))
            hits = sum(len(page.search_for(headings[0])) for page in pdf)
            self.check(f"{name}: PDF opens", len(pdf) == pages, f"{len(pdf)} pages")
        rate = error_rate(text, layer)
        self.check(f"{name}: PDF text equals the text file", rate <= 0.02, f"{rate:.2%} different")
        self.check(f"{name}: Bengali search in the PDF", hits > 0, f"{hits} matches for {headings[0]}")
        other = pypdfium2.PdfDocument(path)
        try:
            second = _plain(" ".join(page.get_textpage().get_text_bounded() for page in other))
        finally:
            other.close()
        whole = normalize(headings[0]).split()[0]
        self.check(f"{name}: words are whole in a second reader", whole in second)

    def _word(self, name: str, path: Path, text: str) -> None:
        import docx
        from docx.oxml.ns import qn

        document = docx.Document(str(path))
        content = _plain(join_lines(p.text for p in document.paragraphs))
        rate = error_rate(text, content)
        self.check(f"{name}: Word file opens and matches", rate <= 0.01, f"{rate:.2%} different")
        font = document.styles["Normal"].element.rPr.rFonts.get(qn("w:cs"))
        self.check(f"{name}: Word file has a Bengali font", bool(font), str(font))


def _page(report: dict[str, Any]) -> str:
    rows = "".join(
        f"<tr class='{'ok' if c['passed'] else 'bad'}'><td>{'✓' if c['passed'] else '✗'}</td>"
        f"<td>{html.escape(c['name'])}</td><td>{html.escape(c['detail'])}</td></tr>"
        for c in report["checks"]
    )
    facts = "".join(
        f"<tr><th>{html.escape(k.replace('_', ' '))}</th><td>{html.escape(str(v))}</td></tr>"
        for k, v in {**report["environment"], "time": report["time"], "duration": f"{report['seconds']} s"}.items()
    )
    verdict = "All checks passed / সব পরীক্ষা সফল" if report["passed"] else "Some checks failed / কিছু পরীক্ষা ব্যর্থ"
    return (
        "<!doctype html><html lang='bn'><meta charset='utf-8'><title>Bangla OCR Studio self-test</title><style>"
        "body{font:15px/1.5 'Segoe UI','Nirmala UI',sans-serif;color:#1b2a4a;max-width:60rem;margin:2rem auto;padding:0 1rem}"
        "h1{font-size:1.4rem}table{border-collapse:collapse;width:100%;margin:1rem 0}"
        "td,th{padding:.35rem .6rem;border-bottom:1px solid #c9d1df;text-align:left;vertical-align:top}"
        ".ok td:first-child{color:#1a7352}.bad{background:#fbeae6}.bad td:first-child{color:#b3402a}"
        f"</style><h1>Bangla OCR Studio self-test</h1><p><strong>{verdict}</strong></p>"
        f"<table>{facts}</table><table>{rows}</table></html>"
    )


def run_self_test(layout: Layout, folder: Path) -> int:
    return 0 if SelfTest(layout, folder.resolve()).run() else 1
