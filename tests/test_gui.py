"""The window: section 9 of the specification, the queue, and updates while OCR runs."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel

from app.gui.queue import State
from app.i18n import LANGUAGES, Translator
from app.paths import Layout, layout
from app.version import APP_VERSION
from tests.helpers import DATA

ROOT = Path(__file__).resolve().parent.parent
TEXTS = {code: json.loads((ROOT / f"app/resources/i18n/{code}.json").read_text(encoding="utf-8")) for code in LANGUAGES}


@pytest.fixture(scope="session")
def application():
    from app.gui import theme

    app = QApplication.instance() or QApplication([])
    theme.apply(app, layout())
    return app


@pytest.fixture
def window(application, tmp_path):
    from app.gui.main_window import MainWindow

    places = layout()
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.json").write_text(json.dumps({"output_dir": str(tmp_path / "out")}), encoding="utf-8")
    window = MainWindow(Layout(places.app_dir, tmp_path / "config", tmp_path / "data"))
    window._ask = lambda key, **params: True  # nobody is there to answer questions
    window.show()
    application.processEvents()
    yield window
    window.runner.stop_processes()
    window.updates.phase = ""
    window.close()
    window.deleteLater()
    application.processEvents()


def wait(condition, seconds: float = 90) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "took too long"
        QApplication.processEvents()
        time.sleep(0.01)


def visible_texts(window) -> list[str]:
    widgets = [*window.findChildren(QAbstractButton), *window.findChildren(QLabel)]
    return [widget.text() for widget in widgets if widget.text()]


# -- layout -----------------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize(
    ("screen", "scale"),
    [((1366, 768), 1.0), ((1366, 768), 1.25), ((1366, 768), 1.5), ((1366, 768), 2.0), ((1920, 1080), 2.0)],
)
def test_start_button_is_always_fully_visible(window, application, language, screen, scale):
    """Windows scaling leaves fewer logical pixels, and the taskbar takes 40 of them."""
    window.set_interface_language(language)
    window.resize(int(screen[0] / scale), int(screen[1] / scale) - 40 - 32)
    application.processEvents()
    assert window.width() <= screen[0] / scale and window.height() <= screen[1] / scale - 40
    button = window.start_button
    assert button.visibleRegion().boundingRect() == QRect(QPoint(0, 0), button.size())
    corner = button.mapTo(window, QPoint(button.width(), button.height()))
    assert corner.x() <= window.width() and corner.y() <= window.height()
    assert button.fontMetrics().horizontalAdvance(button.text()) <= button.width()


@pytest.mark.parametrize("scale", ["1", "1.25", "1.5", "2"])
def test_window_opens_at_every_scale(tmp_path, scale):
    env = {**os.environ, "QT_SCALE_FACTOR": scale, "BANGLA_OCR_DATA_DIR": str(tmp_path)}
    done = subprocess.run([sys.executable, str(ROOT / "main.py"), "--smoke-test"], env=env, timeout=60, check=False)
    assert done.returncode == 0


# -- texts ------------------------------------------------------------------


def test_one_file_is_not_called_files():
    assert Translator("en")("log.added", count=1) == "1 file added"
    assert Translator("en")("log.added", count=2) == "2 files added"
    assert Translator("bn")("log.added", count=1).startswith("১টি ফাইল")


def test_both_languages_are_complete():
    singular = {key for key in TEXTS["en"] if key.endswith(".one")}  # Bengali needs no other form for one
    assert all(key.removesuffix(".one") in TEXTS["en"] for key in singular)
    english, bengali = {key: text for key, text in TEXTS["en"].items() if key not in singular}, TEXTS["bn"]
    assert english.keys() == bengali.keys()
    for key, text in english.items():
        assert set(re.findall(r"\{(\w+)", text)) == set(re.findall(r"\{(\w+)", bengali[key])), key
        assert bengali[key].strip() or key.endswith(".also"), key  # an optional second sentence


def test_required_bengali_messages():
    t = Translator("bn")
    assert t("update.none") == "আপনার Bangla OCR Studio সম্পূর্ণ আপডেটেড।"
    assert t("update.error.offline") == (
        "আপডেট পরীক্ষা করার জন্য ইন্টারনেট সংযোগ প্রয়োজন। আপনার বর্তমান OCR সুবিধা অফলাইনে চালু থাকবে।"
    )


def test_everything_the_window_must_have(window, application):
    window.resize(1160, 760)
    window.set_interface_language("en")
    application.processEvents()
    texts = " | ".join(visible_texts(window))
    for wanted in ("Bangla OCR Studio", APP_VERSION, "Add Files", "Add Folder", "Remove Selected", "Clear Queue", "Smart OCR",
                   "Force OCR", "Searchable PDF", "Plain text", "Markdown", "Word document", "START OCR", "Cancel Processing",
                   "Open Output Folder", "Check for Updates", "Update All", "Tools"):  # fmt: skip
        assert wanted in texts, wanted
    assert window.acceptDrops() or window.drop.acceptDrops()
    window.set_interface_language("bn")
    texts = visible_texts(window)
    assert not [text for text in texts if re.fullmatch(r"[a-z]+\.[a-z_.]+", text)]  # a key without a translation
    assert any("OCR শুরু করুন" in text for text in texts)
    assert json.loads(window.store.path.read_text(encoding="utf-8"))["language"] == "bn"


# -- queue and processing ---------------------------------------------------


def test_queue_takes_files_and_folders(window, tmp_path):
    folder = tmp_path / "নথি" / "ভেতরের ফোল্ডার"
    folder.mkdir(parents=True)
    shutil.copy(DATA / "english.png", folder / "এক.png")
    (folder / "notes.docx").write_bytes(b"no")
    window.add_paths([DATA / "scan_bengali.pdf", tmp_path / "নথি", DATA / "scan_bengali.pdf"])
    assert [entry.path.name for entry in window.model.entries] == ["scan_bengali.pdf", "এক.png"]
    wait(lambda: [entry.pages for entry in window.model.entries] == [2, 1], 30)
    window.table.selectRow(0)
    window.remove_selected()
    assert [entry.path.name for entry in window.model.entries] == ["এক.png"]
    window.clear_queue()
    assert not window.model.entries and window.start_button.isEnabled()


def test_a_whole_batch_from_the_window(window, tmp_path):
    window.settings.notify = False
    window.add_paths([DATA / "english.png", DATA / "damaged.pdf", DATA / "low_resolution.bmp"])
    window.start()
    assert window.runner.running and not window.start_button.isEnabled() and window.cancel_button.isEnabled()
    states, pages = set(), set()

    def finished():
        states.add(window.state_label.toolTip())
        pages.add(window.runner.page)
        return not window.runner.running

    wait(finished)
    assert [entry.state for entry in window.model.entries] == [State.DONE, State.FAILED, State.DONE]
    names = sorted(path.name for path in (tmp_path / "out").iterdir())
    assert names == sorted(f"{n}_OCR.{k}" for n in ("english", "low_resolution") for k in ("pdf", "txt", "md", "docx"))
    assert any("english.png" in text for text in states) and 1 in pages  # file name and page number were shown
    assert "damaged.pdf" in window.activity.toPlainText()
    assert window.start_button.isEnabled() and window.matra.accessibleName() == window.translate("footer.progress")


def test_cancelling_from_the_window(window, tmp_path):
    window.add_paths([DATA / "scan_bengali.pdf"])
    window.start()
    wait(lambda: window.runner.page > 0)
    window.ask_cancel()
    wait(lambda: not window.runner.running, 20)
    assert window.model.entries[0].state is State.CANCELLED
    assert not (tmp_path / "out").exists() or not list((tmp_path / "out").iterdir())
    assert window.start_button.isEnabled()


# -- updates ----------------------------------------------------------------


def test_updates_wait_until_ocr_is_finished(window, monkeypatch):
    from app.gui import updates

    monkeypatch.setattr(window.runner, "running", True)
    monkeypatch.setattr(updates.QMessageBox, "exec", lambda self: pytest.fail("asked during OCR"))
    window.updates._confirm(object(), window)
    assert not window.updates.busy and window.updates._install_when_free


def test_result_of_an_update_is_reported_after_the_restart(window, application):
    window.set_interface_language("bn")
    result = {"status": "installed", "components": ["ocr-pipeline", "app"], "kind": "update"}
    window.places.updates_dir.mkdir(parents=True, exist_ok=True)
    (window.places.updates_dir / "last-result.json").write_text(json.dumps(result), encoding="utf-8")
    window.updates.at_startup()
    application.processEvents()
    assert window.banner.text() == "আপডেট ইনস্টল হয়েছে: Bangla OCR Studio, OCRmyPDF ও এর লাইব্রেরি"
    assert window.banner.isVisible() and window.banner.contentsRect().left() >= 10  # room beside the text
    window.updates.at_startup()  # reported once only
    assert not (window.places.updates_dir / "last-result.json").exists()


def test_offline_check_explains_itself(window, monkeypatch):
    from app.updates import errors

    def offline(self):
        raise errors.Offline("no network")

    monkeypatch.setattr("app.updates.service.UpdateService.check", offline)
    window.set_interface_language("bn")
    window.updates.open_and_check()
    wait(lambda: not window.updates.phase, 20)
    assert "ইন্টারনেট সংযোগ" in window.updates.message and "অফলাইনে চালু থাকবে" in window.updates.message
    window.updates._dialog.close()


def test_update_buttons_show_their_whole_text(window, application, monkeypatch):
    from app.updates.service import State

    rows = window.updates.statuses()
    for row in rows:
        row.state = State.AVAILABLE
    monkeypatch.setattr(window.updates, "statuses", lambda: rows)
    for language in LANGUAGES:
        window.set_interface_language(language)
        dialog = window.updates.open()
        dialog.refresh()
        application.processEvents()
        assert rows and dialog._buttons
        for button in dialog._buttons.values():
            assert button.isVisible() and button.width() >= button.sizeHint().width(), button.text()
        dialog.close()


def test_update_window_says_what_is_happening(window):
    window.set_interface_language("en")
    dialog = window.updates.open()
    for phase, text in (("downloading", "Downloading and checking"), ("installing", "Installing the update")):
        window.updates.phase, window.updates.message = phase, ""
        dialog.refresh()
        assert dialog.banner.text().startswith(text)
    window.updates.phase = ""
    dialog.close()
