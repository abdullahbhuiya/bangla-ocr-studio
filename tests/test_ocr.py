"""Recognition, PDF handling and exports: section 14 of the specification."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import unicodedata
from dataclasses import replace
from pathlib import Path

import pytest

from app.core import errors
from app.core.jobs import OcrOptions
from app.core.lexicon import RARE_LETTERS
from app.paths import WORKER_EXE, layout, worker_command
from tests.helpers import DATA, error_rate, pdf_text, squeeze, truth

pytestmark = pytest.mark.usefixtures("components")
PACKAGED = layout().app_dir / WORKER_EXE  # exists after a build; then the finished program is tested


@pytest.fixture(scope="session")
def process(components, tmp_path_factory):
    """Process a document once per set of options and reuse the result."""
    from app.workers.pipeline import DocumentJob

    finished: dict[str, tuple] = {}

    def run(name: str, **options):
        key = json.dumps([name, options], sort_keys=True)
        if key not in finished:
            folder = tmp_path_factory.mktemp("result")
            notices = []

            def report(event, **data):
                if event == "notice":
                    notices.append(data["code"])

            result = DocumentJob(DATA / name, OcrOptions(output_dir=str(folder), **options), components, report).run()
            finished[key] = (result, notices)
        return finished[key]

    return run


def text_of(result) -> str:
    return squeeze(Path(result.outputs["txt"]).read_text(encoding="utf-8"))


# -- dependencies -----------------------------------------------------------


def test_bundled_components_are_found(components):
    from app.diagnostics.health import health_report

    report = health_report(components, recognise=False)
    assert report["ok"], report["checks"]
    assert {"ben", "eng", "osd"} <= set(report["languages"])
    assert report["versions"]["packages"]["ocrmypdf"] and report["versions"]["packages"]["pymupdf"]


def test_tesseract_runs_with_absolute_paths_and_without_the_users_path(components, monkeypatch):
    from app.ocr import tesseract

    monkeypatch.setenv("PATH", "")
    info = tesseract.describe(components)
    assert info.version.startswith("5.") and info.path.is_absolute()
    env = tesseract.environment(components)
    assert Path(env["TESSDATA_PREFIX"]).samefile(components.tessdata_dir)


def test_missing_tesseract_is_explained(components, tmp_path):
    from app.ocr import tesseract
    from app.paths import Layout

    with pytest.raises(tesseract.TesseractMissing):
        tesseract.version(Layout(tmp_path, tmp_path, tmp_path))


# -- recognition ------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected", "limit"),
    [
        ("scan_bengali.pdf", ("page1", "page2"), 0.02),
        ("english.png", ("english",), 0.01),
        ("two_pages.tiff", ("page2", "english"), 0.01),
        ("low_resolution.bmp", ("page2",), 0.02),
        ("photo_shadow.jpg", ("page1",), 0.03),
        ("tilted.png", ("page2",), 0.02),
        ("sideways.pdf", ("page1",), 0.03),
    ],
)
def test_recognition_quality(process, name, expected, limit):
    result, _ = process(name)
    assert result.pages_read == result.pages and not result.pages_failed
    assert error_rate(truth(*expected), text_of(result)) <= limit


def test_mixed_language_line_keeps_both_scripts(process):
    text = text_of(process("scan_bengali.pdf")[0])
    assert "Political Science" in text and "বিশ্ববিদ্যালয়ের".replace("য়", "\u09df") in text
    assert "The United Nations adopted the Universal Declaration of Human Rights in 1948." in text


def test_letters_that_the_official_model_lacks(process):
    """ঐ, ঔ, ঋ and ঊ in a typeface that the second model was not trained on."""
    wanted = [w.strip("।,?") for w in truth("rare_letters").split() if RARE_LETTERS.search(w)]
    both, once = (text_of(process("rare_letters.png", read_twice=twice)[0]) for twice in (True, False))
    found = sum(word in both.replace("।", " ").replace("?", " ").split() for word in wanted)
    assert found / len(wanted) > 0.85, f"{found} of {len(wanted)}"
    assert not RARE_LETTERS.search(once) and error_rate(truth("rare_letters"), both) < 0.015


def test_conjuncts_reph_yaphala_signs_and_digits(process):
    text = text_of(process("scan_bengali.pdf")[0])
    for word in ("গণতন্ত্র", "সংস্কৃতি", "স্বাস্থ্য", "অর্থনীতি", "কর্মসূচি", "ঐক্যবদ্ধ", "ন্যায়", "২০০৮", "১৮"):
        assert squeeze(word) in text, word


@pytest.mark.parametrize("name", ["scan_bengali.pdf", "tilted.png", "sideways.pdf", "legacy_font.pdf", "mixed_tagged.pdf"])
def test_pdf_text_layer_matches_the_recognised_text(process, name):
    result, _ = process(name)
    layer = squeeze(" ".join(pdf_text(Path(result.outputs["pdf"]))))
    assert error_rate(text_of(result), layer) < 0.002


def test_searching_the_pdf_finds_words_where_they_are_printed(process):
    import pymupdf

    result, _ = process("tilted.png")
    with pymupdf.open(result.outputs["pdf"]) as pdf:
        page = pdf[0]
        places = page.search_for(squeeze("জবাবদিহিতা"))
        assert len(places) == 1
        pixels = page.get_pixmap(clip=places[0], dpi=150, colorspace=pymupdf.csGRAY)
        dark = sum(value < 128 for value in pixels.samples) / len(pixels.samples)
        assert dark > 0.12  # the box covers printed letters, not paper


def test_other_pdf_readers_see_whole_words(process):
    import pypdfium2

    result, _ = process("scan_bengali.pdf")
    pdf = pypdfium2.PdfDocument(result.outputs["pdf"])
    text = squeeze(" ".join(page.get_textpage().get_text_bounded() for page in pdf))
    pdf.close()
    assert error_rate(text_of(result), text) < 0.01


# -- existing text ----------------------------------------------------------


def test_smart_ocr_leaves_digital_pdf_alone(process):
    result, notices = process("digital_tagged.pdf")
    assert (result.pages_read, result.pages_kept) == (0, 2) and "notice.all_text" in notices
    assert Path(result.outputs["pdf"]).read_bytes() == (DATA / "digital_tagged.pdf").read_bytes()
    assert error_rate(truth("page1", "page2"), text_of(result)) < 0.01


def test_smart_ocr_reads_only_scanned_pages_and_keeps_order(process):
    result, _ = process("mixed_tagged.pdf")
    assert (result.pages, result.pages_read, result.pages_kept) == (3, 1, 2)
    assert error_rate(truth("page1", "page2", "page2"), text_of(result)) < 0.02


def test_tags_bookmarks_and_digital_pages_survive(process):
    import pikepdf

    result, _ = process("mixed_tagged.pdf")
    with pikepdf.open(DATA / "mixed_tagged.pdf") as before, pikepdf.open(result.outputs["pdf"]) as after:
        assert "/StructTreeRoot" in after.Root and bool(after.Root.MarkInfo.Marked)
        with after.open_outline() as outline:
            assert [str(item.title) for item in outline.root] == ["শেষ পৃষ্ঠা"]
        for index in (0, 2):
            assert before.pages[index].Contents.read_bytes() == after.pages[index].Contents.read_bytes()
        assert len(after.pages) == 3


@pytest.mark.parametrize(
    ("name", "notice", "expected"),
    [
        ("legacy_font.pdf", "notice.legacy_font", ("page1", "page2")),
        ("old_bad_layer.pdf", "notice.garbled", ("page1", "page2")),
    ],
)
def test_unusable_text_is_read_again(process, name, notice, expected):
    result, notices = process(name)
    assert notice in notices and result.pages_read == 2
    assert error_rate(truth(*expected), text_of(result)) < 0.03


def test_scan_with_printed_footer_is_read(process):
    result, _ = process("scan_with_stamp.pdf")
    text = text_of(result)
    assert result.pages_read == 1 and squeeze("গণতন্ত্র ও নাগরিক দায়িত্ব") in text and "TestScanner" in text


def test_force_ocr_reads_every_page_and_warns(process):
    result, notices = process("digital_tagged.pdf", mode="force", formats=["pdf", "txt"])
    assert result.pages_read == 2 and result.pages_kept == 0
    assert "notice.force_tagged" in notices and "notice.force_tagged" in result.warnings
    assert error_rate(truth("page1", "page2"), text_of(result)) < 0.03


def test_original_page_image_is_not_changed(process):
    import pikepdf

    result, _ = process("scan_bengali.pdf")

    def pictures(path):
        with pikepdf.open(path) as pdf:
            return [bytes(image.read_raw_bytes()) for page in pdf.pages for image in page.images.values()]

    assert pictures(result.outputs["pdf"]) == pictures(DATA / "scan_bengali.pdf")


def test_straighten_levels_the_visible_page(process):
    import pymupdf

    from app.ocr.preprocess import estimate_tilt
    from app.pdf.inspect import render_small

    crooked, _ = process("tilted.png")
    level, _ = process("tilted.png", straighten=True, formats=["pdf"])
    with pymupdf.open(crooked.outputs["pdf"]) as a, pymupdf.open(level.outputs["pdf"]) as b:
        assert abs(estimate_tilt(render_small(a[0]))) > 3
        assert abs(estimate_tilt(render_small(b[0]))) < 0.5


# -- exports ----------------------------------------------------------------


def test_text_file_is_valid_unicode(process):
    raw = Path(process("scan_bengali.pdf")[0].outputs["txt"]).read_bytes()
    text = raw.decode("utf-8")
    assert "\ufffd" not in text and "\r\n" in text
    assert "--- পৃষ্ঠা ২ / Page 2 ---" in text
    assert not any(unicodedata.category(ch) in ("Co", "Cn") for ch in text)


def test_text_options(process):
    raw = Path(process("scan_bengali.pdf", formats=["txt"], page_markers=False, txt_bom=True, join_lines=True)[0].outputs["txt"])
    text = raw.read_bytes()
    assert text.startswith(b"\xef\xbb\xbf") and b"Page 2" not in text


def test_markdown_has_headings_paragraphs_and_pages(process):
    text = Path(process("scan_bengali.pdf")[0].outputs["md"]).read_text(encoding="utf-8")
    assert text.count("\n---\n") == 1 and "<!-- Page 2 -->" in text
    headings = [line.lstrip("# ") for line in text.splitlines() if line.startswith("#")]
    for heading in ("গণতন্ত্র ও নাগরিক দায়িত্ব", "নির্বাচন ও প্রতিনিধিত্ব", "সংস্কৃতি ও ঐতিহ্য", "স্থানীয় সরকার"):
        assert squeeze(heading) in headings, heading
    assert len(headings) == 4


def test_word_file_opens_with_bengali_fonts(process):
    import docx
    from docx.oxml.ns import qn

    document = docx.Document(process("scan_bengali.pdf")[0].outputs["docx"])
    text = squeeze(" ".join(p.text for p in document.paragraphs))
    assert error_rate(truth("page1", "page2"), text) < 0.02
    assert [p.style.name for p in document.paragraphs if p.style.name.startswith("Heading")].count("Heading 1") >= 1
    for name in ("Normal", "Heading 1"):
        fonts = document.styles[name].element.rPr.rFonts
        assert {fonts.get(qn(slot)) for slot in ("w:ascii", "w:hAnsi", "w:cs")} == {"Nirmala UI"}
        assert document.styles[name].element.rPr.find(qn("w:lang")).get(qn("w:bidi")) == "bn-BD"
    assert 'w:type="page"' in document.element.xml


def test_all_formats_say_the_same(process):
    import docx

    result, _ = process("mixed_tagged.pdf")
    text = text_of(result)
    word = squeeze(" ".join(p.text for p in docx.Document(result.outputs["docx"]).paragraphs))
    assert error_rate(text, word) < 0.001


# -- unusual input ----------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "error"),
    [("protected.pdf", errors.ProtectedPdf), ("damaged.pdf", errors.DamagedFile), ("nowhere.pdf", errors.FileMissing)],
)
def test_problem_files_are_explained(process, name, error):
    with pytest.raises(error):
        process(name)


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows programs have trouble with such folders")
def test_models_in_a_bengali_folder(components, tmp_path, monkeypatch):
    """Tesseract cannot open models under C:\\Users\\রহিম by themselves."""
    from app.core import workspace
    from app.ocr import second_reading, tesseract

    program = tmp_path / "রহিম" / "BanglaOCRStudio"
    for part in ("tesseract", "tessdata"):
        shutil.copytree(components.app_dir / "components" / part, program / "components" / part)
    reading = tmp_path / "রহিম" / "reading"
    shutil.copytree(second_reading.resources_dir() / "reading", reading)
    monkeypatch.setattr(second_reading, "resources_dir", lambda: reading.parent)
    monkeypatch.setenv("ProgramData", str(tmp_path / "ProgramData"))
    where = replace(components, app_dir=program, data_dir=tmp_path / "রহিম" / "data")
    image = tmp_path / "page.png"
    shutil.copy(DATA / "tilted.png", image)
    assert workspace.plain_copy(where.tessdata_dir, where).is_relative_to(tmp_path / "ProgramData")
    assert tesseract.describe(where).languages == ("ben", "eng", "osd")
    result = tesseract.run(where, [str(image), "stdout", "-l", "ben+eng"])
    assert result.returncode == 0 and len(result.stdout.decode("utf-8")) > 200
    assert second_reading.read_again(image, where, 60).lines
    workspace.clear_work(where)
    assert list((tmp_path / "ProgramData").rglob("ben.traineddata"))  # still in use by this process


def link_or_copy(source: str, target: str) -> None:
    try:
        os.link(source, target)
    except OSError:  # on another drive
        shutil.copyfile(source, target)


@pytest.mark.skipif(sys.platform != "win32" or not PACKAGED.exists(), reason="needs the packaged Windows program")
def test_program_under_a_bengali_user_name(components, tmp_path):
    """Everything under C:\\Users\\রহিম: the program, its settings, its temporary files and the document."""
    home = tmp_path / "রহিম উদ্দিন"
    program = home / "Programs" / "BanglaOCRStudio"
    shutil.copytree(components.app_dir, program, copy_function=link_or_copy)
    source = home / "নথি.png"
    shutil.copy(DATA / "tilted.png", source)
    places = {"USERPROFILE": home, "APPDATA": home / "Roaming", "LOCALAPPDATA": home / "Local", "TEMP": home, "TMP": home}
    environment = {**os.environ, **{name: str(path) for name, path in places.items()}}
    environment["ProgramData"] = str(tmp_path / "ProgramData")
    for name in ("TESSDATA_PREFIX", "BOS_APP_DIR", "BANGLA_OCR_DATA_DIR"):
        environment.pop(name, None)
    command = [str(program / WORKER_EXE), "run", str(source), "--output", str(home / "ফলাফল")]
    result = subprocess.run(command, capture_output=True, env=environment, timeout=300)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    text = squeeze((home / "ফলাফল" / "নথি_OCR.txt").read_text(encoding="utf-8"))
    assert error_rate(squeeze(truth("page2")), text) < 0.02


def test_bengali_file_and_folder_names(components, tmp_path):
    from app.workers.pipeline import DocumentJob

    folder = tmp_path / "আমার নথি"
    folder.mkdir()
    source = folder / "ইতিহাস ও সমাজ.png"
    shutil.copy(DATA / "english.png", source)
    before = source.read_bytes()
    result = DocumentJob(source, OcrOptions(formats=["txt", "pdf"]), components, lambda *a, **k: None).run()
    assert Path(result.outputs["txt"]) == folder / "ইতিহাস ও সমাজ_OCR.txt"
    again = DocumentJob(source, OcrOptions(formats=["txt", "pdf"]), components, lambda *a, **k: None).run()
    assert Path(again.outputs["txt"]) == folder / "ইতিহাস ও সমাজ_OCR (2).txt"  # nothing is overwritten
    assert source.read_bytes() == before


# -- the OCR process --------------------------------------------------------


class Worker:
    """Talks to the OCR process exactly as the window does."""

    def __init__(self, data_dir: Path) -> None:
        env = {**os.environ, "BANGLA_OCR_DATA_DIR": str(data_dir)}
        command = [str(PACKAGED)] if PACKAGED.exists() else worker_command()
        self.process = subprocess.Popen(
            [*command, "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env
        )

    def send(self, **request) -> None:
        self.process.stdin.write(json.dumps(request).encode() + b"\n")
        self.process.stdin.flush()

    def until(self, *events: str) -> list[dict]:
        seen = []
        for raw in self.process.stdout:
            seen.append(json.loads(raw))
            if seen[-1]["event"] in events:
                return seen
        raise AssertionError(f"the process ended; last events: {seen[-3:]}")


@pytest.fixture
def worker(tmp_path):
    running = Worker(tmp_path / "user")
    yield running
    if running.process.poll() is None:
        running.process.kill()
    running.process.wait()


def test_batch_of_files_with_one_bad_file(worker, tmp_path):
    options = OcrOptions(output_dir=str(tmp_path / "out"), formats=["txt"]).to_dict()
    names = ["english.png", "damaged.pdf", "low_resolution.bmp"]
    for index, name in enumerate(names):
        worker.send(cmd="process", id=index, path=str(DATA / name), options=options)
    outcomes = [worker.until("finished", "failed")[-1] for _ in names]
    assert [(o["id"], o["event"]) for o in outcomes] == [(0, "finished"), (1, "failed"), (2, "finished")]
    assert outcomes[1]["code"] == "error.damaged"
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["english_OCR.txt", "low_resolution_OCR.txt"]
    worker.send(cmd="shutdown")
    assert worker.process.wait(timeout=20) == 0


def test_requests_are_heard_while_a_document_is_being_read(worker, tmp_path):
    options = OcrOptions(output_dir=str(tmp_path / "out"), formats=["txt"]).to_dict()
    finished = []
    for index in range(3):
        worker.send(cmd="process", id=index, path=str(DATA / "english.png"), options=options)
        finished += [event["id"] for event in worker.until("page") if event["event"] == "finished"]
        # Tesseract is running now, and the next request arrives in the middle of its work.
    while len(finished) < 3:
        finished.append(worker.until("finished")[-1]["id"])
    assert finished == [0, 1, 2]


def test_progress_names_the_page(worker, tmp_path):
    options = OcrOptions(output_dir=str(tmp_path / "out"), formats=["txt"]).to_dict()
    worker.send(cmd="process", id=1, path=str(DATA / "scan_bengali.pdf"), options=options)
    events = worker.until("finished")
    pages = [e for e in events if e["event"] == "page" and e["state"] == "finished"]
    assert sorted(e["page"] for e in pages) == [1, 2]
    assert [e["done"] for e in pages] == [1, 2] and all(e["total"] == 2 for e in pages)


def test_cancelling_keeps_finished_files_and_leaves_nothing_half_done(worker, tmp_path):
    out = tmp_path / "out"
    source = tmp_path / "scan.pdf"
    shutil.copy(DATA / "scan_bengali.pdf", source)
    original = source.read_bytes()
    options = OcrOptions(output_dir=str(out)).to_dict()
    worker.send(cmd="process", id=1, path=str(DATA / "english.png"), options=options)
    worker.until("finished")
    finished = {path.name: path.read_bytes() for path in out.iterdir()}
    assert len(finished) == 4

    worker.send(cmd="process", id=2, path=str(source), options=options)
    worker.until("page")
    started = time.monotonic()
    worker.send(cmd="cancel")
    worker.until("cancelled")
    worker.process.wait(timeout=10)
    assert time.monotonic() - started < 8
    assert {path.name: path.read_bytes() for path in out.iterdir()} == finished
    assert source.read_bytes() == original


def test_page_counts_for_the_queue(worker):
    for name, pages in (("mixed_tagged.pdf", 3), ("two_pages.tiff", 2), ("english.png", 1)):
        worker.send(cmd="probe", path=str(DATA / name))
        assert worker.until("probed")[-1]["pages"] == pages
    worker.send(cmd="probe", path=str(DATA / "protected.pdf"))
    assert worker.until("probe_failed")[-1]["code"] == "error.protected"
