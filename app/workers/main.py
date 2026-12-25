"""Entry point of the OCR process and of the command line.

    BanglaOCRWorker run scan.pdf photo.jpg --output D:\\Results
    BanglaOCRWorker self-test --report D:\\Results\\report
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import sys
import tempfile
from pathlib import Path
from typing import Any

from app.version import APP_NAME, APP_VERSION


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="BanglaOCRWorker", description=f"{APP_NAME} {APP_VERSION}")
    parser.add_argument("--version", action="version", version=APP_VERSION)
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("serve", help="used by the window")

    run = commands.add_parser("run", help="process files from the command line")
    run.add_argument("files", nargs="+", type=Path)
    run.add_argument("--output", type=Path, help="folder for the results (default: beside each file)")
    run.add_argument("--formats", default="pdf,txt,md,docx", help="any of pdf,txt,md,docx")
    run.add_argument("--languages", default="ben+eng", help="for example ben, eng or ben+eng")
    run.add_argument("--force", action="store_true", help="read every page again, even pages with text")
    run.add_argument("--no-rotate", action="store_true", help="do not turn sideways pages")
    run.add_argument("--straighten", action="store_true", help="also level crooked pages in the PDF")
    run.add_argument("--enhance", choices=("auto", "strong", "off"), default="auto")
    run.add_argument("--read-once", action="store_true", help="skip the second Bengali model; faster, more mistakes")
    run.add_argument("--json", action="store_true", help="print results as JSON")

    health = commands.add_parser("health-check", help="check every bundled component")
    health.add_argument("--no-ocr", action="store_true", help="skip the test recognition")

    test = commands.add_parser("self-test", help="process the bundled samples and check every output")
    test.add_argument("--report", type=Path, required=True, help="folder for the report and results")
    return parser


def _run_files(arguments: argparse.Namespace, layout: Any) -> int:
    from app.core import errors
    from app.core.jobs import OcrOptions
    from app.i18n import Translator
    from app.workers.pipeline import DocumentJob

    options = OcrOptions(
        languages=arguments.languages.split("+"),
        mode="force" if arguments.force else "smart",
        formats=[kind for kind in arguments.formats.lower().split(",") if kind],
        output_dir=str(arguments.output.resolve()) if arguments.output else None,
        auto_rotate=not arguments.no_rotate,
        straighten=arguments.straighten,
        enhance=arguments.enhance,
        read_twice=not arguments.read_once,
    )
    translate = Translator("en")
    failures, results = 0, []
    for path in arguments.files:

        def report(event: str, **data: Any) -> None:
            if arguments.json:
                return
            if event == "page" and data["state"] != "started":
                print(f"  page {data['page']} ({data['done']} of {data['total']})", flush=True)
            elif event == "notice":
                print("  " + translate(data["code"], **data["params"]), flush=True)

        if not arguments.json:
            print(path, flush=True)
        try:
            result = DocumentJob(path.resolve(), options, layout, report).run()
        except errors.OcrStudioError as exc:
            failures += 1
            message = translate(exc.code, **exc.params)
            results.append({"source": str(path), "error": exc.code, "message": message, "detail": exc.detail})
            if not arguments.json:
                print(f"  {message} {exc.detail}".rstrip(), file=sys.stderr)
            continue
        results.append(result.to_dict())
        if not arguments.json:
            for output in result.outputs.values():
                print(f"  {output}")
    if arguments.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return 1 if failures else 0


def main() -> None:
    from app.bootstrap import activate_components

    layout = activate_components()  # before freeze_support, so child processes find the components
    multiprocessing.freeze_support()

    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    arguments = _parser().parse_args()

    from app.logging_setup import configure
    from app.workers.children import bind_children, lower_priority

    layout.ensure_user_dirs()
    configure(layout, "worker", to_stderr=arguments.command != "serve")
    bind_children()

    from app.core.workspace import clear_work, work_root

    clear_work(layout)
    if arguments.command == "serve":
        from app.workers.server import Server

        lower_priority()
        tempfile.tempdir = str(work_root(layout))
        sys.exit(Server(layout).run())
    tempfile.tempdir = str(work_root(layout))
    if arguments.command == "run":
        sys.exit(_run_files(arguments, layout))
    if arguments.command == "health-check":
        from app.diagnostics.health import health_report

        report = health_report(layout, recognise=not arguments.no_ocr)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        sys.exit(0 if report["ok"] else 1)
    if arguments.command == "self-test":
        from app.diagnostics.selftest import run_self_test

        sys.exit(run_self_test(layout, arguments.report))
