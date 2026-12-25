"""The second Bengali reading: word lists, repairs and the choice between two readings."""

from __future__ import annotations

import subprocess

import pytest

from app.core import lexicon
from app.core.bengali import normalize
from app.core.models import Line
from app.core.paragraphs import Row, build_paragraphs, join_markers
from app.ocr import second_reading
from app.ocr.hocr import PrintedLine, Reading, Word


def test_real_words_are_known():
    for word in ("বাংলাদেশের", "সরকার", "ঐতিহাসিক", "ঋণখেলাপিদের", "ক্ষুদ্রঋণ", "ঔপনিবেশিকতার", "ঊর্ধ্বগতি", "১৯৭১", "২৫টি",
                 "“গণতন্ত্র”,", "খাদ্য-নিরাপত্তা"):  # fmt: skip
        assert lexicon.is_known(normalize(word)), word
    for word in ("এতিহাসিক", "খণখেলাপি", "ক্ষুদ্রখণ", "কাঁরতে", "ঊপজেলা", "ঐবং"):
        assert not lexicon.is_known(normalize(word)), word


@pytest.mark.parametrize(
    ("seen", "meant"),
    [
        ("এতিহাসিক", "ঐতিহাসিক"), ("এঁতিহ্য", "ঐতিহ্য"), ("৩কমত্য", "ঐকমত্য"), ("3/ক্যপরিষদ", "ঐক্যপরিষদ"),
        ("ও'পনিবেশিক", "ঔপনিবেশিক"), ("ওপন্যাসিক।", "ঔপন্যাসিক।"), ("ওঁষধ", "ঔষধ"), ("ঔতিহ্য", "ঐতিহ্য"),
        ("খণের", "ঋণের"), ("ঝণগ্রস্ত", "ঋণগ্রস্ত"), ("কৃষিখণ", "কৃষিঋণ"), ("ক্ষুদ্রখণ", "ক্ষুদ্রঋণ"), ("খষিদের", "ঋষিদের"),
        ("উর্ধবগতি", "ঊর্ধ্বগতি"), ("ভর্ধ্বতন", "ঊর্ধ্বতন"),
    ],
)  # fmt: skip
def test_rare_letters_are_restored(seen, meant):
    assert lexicon.restore_rare_letter(normalize(seen)) == normalize(meant)


def test_words_that_only_look_similar_stay():
    for word in ("গণ", "গণের", "খণ্ড", "ওষুধ", "এবং", "একমত", "ওজন", "উর্বর", "এশিয়া", "চাঁদপুর", "বাঁশখালী", "পাঁচ", "হাঁসপাতাল"):
        word = normalize(word)
        assert lexicon.restore_i_sign(lexicon.restore_rare_letter(word)) == word


def test_old_linotype_print_is_repaired():
    for seen, meant in (("কাঁরতে", "করিতে"), ("আঁধকার", "অধিকার"), ("পাঁরমাণ", "পরিমাণ"), ("আঁম", "আমি")):
        assert lexicon.restore_i_sign(normalize(seen)) == normalize(meant)


def test_faint_a_sign_is_not_a_full_stop():
    for seen, meant in (("ইত্য।দি", "ইত্যাদি"), ("পরিকল্পন।", "পরিকল্পনা"), ("রামমে।হনের", "রামমোহনের"), ("পরিবারগুলে।", "পরিবারগুলো")):
        assert lexicon.restore_a_sign(normalize(seen)) == normalize(meant)
    for word in ("ছিল।", "আসিত।", "বন্যা।", "হয়।তারপর", "।", "১৯৭১।"):
        assert lexicon.restore_a_sign(normalize(word)) == normalize(word)


def reading(*words: tuple[str, float, float, float], top: float = 0) -> Reading:
    """One printed line; each word is (text, left, right, confidence)."""
    printed = [Word(text, (left, top, right, top + 40), confidence) for text, left, right, confidence in words]
    return Reading(1000, 100, 300, [PrintedLine((0, top, 1000, top + 40), 40, 0, printed)])


def test_real_bengali_word_beats_latin_letters():
    first = reading(("এক", 0, 50, 95), ("TITY", 60, 200, 70), ("ঐতিহ্য", 210, 300, 60))
    second = reading(("এক", 0, 50, 90), ("দায়িত্ব", 60, 200, 60), ("ঐতিহ্য", 210, 300, 60))
    assert second_reading.combine(first, second) == [["এক", normalize("দায়িত্ব"), "ঐতিহ্য"]]


def test_english_words_stay_english():
    first = reading(("responsive", 0, 100, 91), ("UNDP", 110, 200, 93), ("2024", 210, 300, 95))
    second = reading(("£০০১০:০ঘ০", 0, 100, 40), ("গাঘি২", 110, 200, 45), ("২০২৪", 210, 300, 30))
    assert second_reading.combine(first, second)[0][:2] == ["responsive", "UNDP"]


def test_english_words_are_not_replaced_by_digits():
    first = reading(("of", 0, 40, 90), ("the", 50, 100, 52), ("Trans-Himalayan", 110, 300, 87))
    second = reading(("০৫", 0, 40, 57), ("৪১৬", 50, 100, 60), ("11:3:8", 110, 300, 17))
    assert second_reading.combine(first, second) == [["of", "the", "Trans-Himalayan"]]


def test_every_place_in_the_pdf_is_kept():
    first = reading(("৩", 0, 20, 50), ("ক্যবদ্ধ", 25, 100, 60), ("আন্দোলন", 110, 200, 95))
    second = reading(("ঐক্যবদ্ধ", 0, 100, 80), ("আন্দোলন", 110, 200, 90))
    assert second_reading.combine(first, second) == [["ঐক্যবদ্ধ", "", "আন্দোলন"]]
    split = reading(("সরকারএবং", 0, 200, 60))
    parts = reading(("সরকার", 0, 95, 90), ("এবং", 105, 200, 90))
    assert second_reading.combine(split, parts) == [["সরকার এবং"]]


def test_specks_and_mixed_numbers():
    first = reading(("«", 0, 5, 20), ("দেশের", 20, 100, 95), ("1৯৭1", 110, 180, 70))
    second = reading(("দেশের", 20, 100, 95), ("1৯৭1", 110, 180, 70))
    assert second_reading.combine(first, second) == [["", "দেশের", "১৯৭১"]]


def test_reading_goes_on_if_the_second_model_fails(monkeypatch, tmp_path):
    def broken(*args, **kwargs):
        raise subprocess.TimeoutExpired("tesseract", 1)

    monkeypatch.setattr(second_reading.tesseract, "run", broken)
    assert second_reading.read_again(tmp_path / "page.png", None, 1) is None
    assert second_reading.combine(reading(("খণের", 0, 90, 80)), None) == [["ঋণের"]]


def test_only_bengali_pages_are_read_twice():
    assert second_reading.is_wanted(reading(("দেশ", 0, 1, 9), ("ও", 2, 3, 9), ("মানুষ", 4, 5, 9), ("UNDP", 6, 7, 9)))
    assert not second_reading.is_wanted(reading(*[("words", i, i + 1, 90) for i in range(9)], ("দেশ", 20, 21, 9)))


def test_list_numbers_return_to_their_items():
    def row(text, left, right, top, block):
        return Row(Line(text, left, top, right, top + 10, size=10), block)

    rows = [
        row("১।", 0, 8, 0, 0), row("২।", 0, 8, 30, 0),
        row("প্রথম দাবি এই যে", 30, 200, 0, 1), row("বিল বাতিল করিতে হইবে।", 30, 160, 12, 1),
        row("দ্বিতীয় দাবি।", 30, 120, 30, 1),
    ]  # fmt: skip
    blocks = build_paragraphs(join_markers(rows), measured=True)
    assert [" ".join(line.text for line in block.lines) for block in blocks] == [
        "১। প্রথম দাবি এই যে বিল বাতিল করিতে হইবে।", "২। দ্বিতীয় দাবি।",
    ]  # fmt: skip
