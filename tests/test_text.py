"""Bengali Unicode handling and output names."""

from __future__ import annotations

import pytest

from app.core import bengali
from app.core.bengali import TextProblem, assess_text, clean_ocr_word, normalize, tidy_extracted
from app.core.models import join_lines
from app.core.naming import output_names, safe_stem
from app.exporters.markdown import escape


def test_every_form_of_a_letter_becomes_the_one_keyboards_type():
    for split, joined in (("\u09af\u09bc", "\u09df"), ("\u09a1\u09bc", "\u09dc"), ("\u09a2\u09bc", "\u09dd")):
        assert normalize(split) == normalize(joined) == joined
    assert normalize("ক\u09c7\u09be") == "ক\u09cb" and normalize("ক\u09c7\u09d7") == "ক\u09cc"


def test_normalising_twice_changes_nothing():
    sample = "হৃদয়, দৃঢ়, বাড়ি, কৌশল, র\u200dযাব, উদ্\u200cযাপন, অ্যাপ, ১২৩, English"
    assert normalize(normalize(sample)) == normalize(sample)
    assert "\u200d" in normalize(sample) and "\u200c" in normalize(sample)  # joiners inside words have meaning


@pytest.mark.parametrize(
    ("found", "expected"),
    [("হয়|", "হ\u09df।"), ("স্বাাধীনতা", "স্বাধীনতা"), ("অামার", "আমার"), ("Hello|", "Hello|"), ("|", "|")],
)
def test_common_recognition_slips(found, expected):
    assert clean_ocr_word(found) == expected


def test_danda_joins_the_word_before_it():
    assert bengali.attach_dandas(["করা", "হলো", "|"]) == ["করা", "হলো।", ""]
    assert bengali.attach_dandas(["|", "নাম", "|", "বয়স", "|"]) == ["|", "নাম", "|", "বয়স", "|"]  # a table


def test_spaces_around_bengali_punctuation():
    assert tidy_extracted("রাষ্ট্র , সরকার ,জনগণ ।") == "রাষ্ট্র, সরকার, জনগণ।"
    assert tidy_extracted("মোট ১,০০,০০০ টাকা") == "মোট ১,০০,০০০ টাকা"


@pytest.mark.parametrize(
    ("text", "fonts", "problem"),
    [
        ("বাংলাদেশের সংবিধান ১৯৭২ সালে গৃহীত হয়।", [], TextProblem.NONE),
        ("An ordinary English page about elections.", ["ArialMT"], TextProblem.NONE),
        ("evsjv‡`k GKwU ¯^vaxb I mve©‡fŠg ivóª|", ["ABCDEF+SutonnyMJ"], TextProblem.LEGACY_FONT),
        ("বাংলা ভাষা ইিতহাস সােলর মাচ বাংলােদশর ঘাষণা মােসর িবজয় অিজত রােখ দেশর িবজ্ঞােনর সােথ", [], TextProblem.BROKEN_ORDER),
        ("\ufffd\ufffd\ufffd বাংলা \ufffd\ufffd", [], TextProblem.UNMAPPED),
        ("   ", [], TextProblem.EMPTY),
    ],
)
def test_text_quality(text, fonts, problem):
    assert assess_text(text, fonts).problem is problem


@pytest.mark.parametrize("name", ["SutonnyOMJ", "SolaimanLipi", "Nikosh", "Kalpurush", "NotoSansBengali", "Vrinda"])
def test_unicode_fonts_are_not_mistaken_for_old_ones(name):
    assert not bengali.is_legacy_font(name)


def test_lines_join_into_paragraphs():
    assert join_lines(["প্রথম লাইন", "দ্বিতীয় লাইন"]) == "প্রথম লাইন দ্বিতীয় লাইন"
    assert join_lines(["The parlia-", "ment met"]) == "The parliament met"
    assert join_lines(["ঢাকা-", "চট্টগ্রাম মহাসড়ক"]) == "ঢাকা-চট্টগ্রাম মহাসড়ক"
    assert join_lines(["এই গুরুত্ব-", "পূর্ণ প্রশ্ন"]) == "এই গুরুত্বপূর্ণ প্রশ্ন"
    assert join_lines(["তিনি বলেন -", "না"]) == "তিনি বলেন - না"


def test_markdown_escaping():
    assert escape("# not a heading") == "\\# not a heading"
    assert escape("a*b_c [x]") == "a\\*b\\_c \\[x\\]"
    assert escape("1. first") == "1. first"


def test_output_names(tmp_path):
    names, attempt = output_names(tmp_path, "scan", ["pdf", "txt"])
    assert attempt == 1 and names["pdf"].name == "scan_OCR.pdf"
    names["txt"].touch()  # one taken name moves the whole set on
    names, attempt = output_names(tmp_path, "scan", ["pdf", "txt"])
    assert attempt == 2 and {p.name for p in names.values()} == {"scan_OCR (2).pdf", "scan_OCR (2).txt"}


@pytest.mark.parametrize(("name", "safe"), [("a:b?", "a_b_"), ("CON", "_CON"), ("..", "document"), ("নথি ১", "নথি ১")])
def test_names_windows_accepts(name, safe):
    assert safe_stem(name) == safe
