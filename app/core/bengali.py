"""Bengali text handling: Unicode forms, clean-up and quality checks."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

ZWNJ, ZWJ = "\u200c", "\u200d"
HASANTA, NUKTA = "\u09cd", "\u09bc"
DANDA = "\u0964"

_VOWEL_SIGNS = "\u09be-\u09cc\u09d7\u09e2\u09e3"
_CONSONANTS = "\u0995-\u09b9\u09ce\u09dc\u09dd\u09df\u09f0\u09f1"
_LETTERS = f"\u0985-\u0994{_CONSONANTS}"
_BENGALI = re.compile("[\u0980-\u09ff]")

# NFC splits these three letters in two, because Unicode excludes them from
# composition. Bengali keyboards type the single letter, so the joined form is
# what people search for.
_JOINED = {
    "\u09a1\u09bc": "\u09dc",  # ড়
    "\u09a2\u09bc": "\u09dd",  # ঢ়
    "\u09af\u09bc": "\u09df",  # য়
}
_JOINED_RE = re.compile("|".join(_JOINED))
_REPEATED_SIGN = re.compile(f"([{_VOWEL_SIGNS}{HASANTA}{NUKTA}\u0981\u0982])\\1+")
_LONE_JOINER = re.compile(f"(?:(?<=\\s)|^)[{ZWNJ}{ZWJ}]+|[{ZWNJ}{ZWJ}]+(?=\\s|$)")
_REPEATED_JOINER = re.compile(f"([{ZWNJ}{ZWJ}])[{ZWNJ}{ZWJ}]+")

_BENGALI_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def to_bengali_digits(value: object) -> str:
    return str(value).translate(_BENGALI_DIGITS)


def has_bengali(text: str) -> bool:
    return bool(_BENGALI.search(text))


def normalize(text: str) -> str:
    """Put Bengali text into the one form that keyboards produce.

    The result is canonically equivalent to the input, apart from joiners that
    have no neighbour to act on and signs that were doubled by mistake.
    """
    if text.isascii():
        return text
    text = unicodedata.normalize("NFC", text)
    text = _JOINED_RE.sub(lambda m: _JOINED[m.group()], text)
    text = text.replace("\u0985\u09be", "\u0986")  # অ + া is a mistyped আ
    text = _REPEATED_SIGN.sub(r"\1", text)
    text = _REPEATED_JOINER.sub(r"\1", text)
    return _LONE_JOINER.sub("", text)


def clean_ocr_word(word: str) -> str:
    """Normalise one recognised word and repair a danda read as a bar."""
    word = normalize(word)
    if len(word) > 1 and word[-1] == "|" and _BENGALI.match(word[-2]):
        word = word[:-1] + DANDA
    return word


def attach_dandas(words: list[str]) -> list[str]:
    """Join a full stop to the word before it, keeping the list's length.

    Tesseract often sets the danda apart and sometimes reads it as a bar. A
    line that starts with a bar, or has several, is a table row and stays.
    """
    bars = words.count("|")
    is_table = bars >= 3 or bool(words) and words[0] == "|"
    result = list(words)
    for index in range(1, len(result)):
        mark = result[index]
        if mark in (DANDA, "\u0965") or (mark == "|" and not is_table):
            before = next((i for i in range(index - 1, -1, -1) if result[i]), None)
            if before is not None and _BENGALI.match(result[before][-1]):
                result[before] += DANDA if mark == "|" else mark
                result[index] = ""
    return result


_SPACE_BEFORE = re.compile(r"[ \t]+([,;:!?\u0964\u0965)\]}])")
_NO_SPACE_AFTER = re.compile(r"([,;\u0964\u0965])(?=[\u0980-\u09ff](?<![০-৯]))")


def tidy_extracted(text: str) -> str:
    """Clean text taken from a digital PDF, where spaces often drift."""
    text = normalize(text.replace("\u00a0", " ").replace("\u00ad", ""))
    if has_bengali(text):
        text = _SPACE_BEFORE.sub(r"\1", text)
        text = _NO_SPACE_AFTER.sub(r"\1 ", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


# --------------------------------------------------------------------------
# Is the text inside a PDF worth keeping?
# --------------------------------------------------------------------------


class TextProblem(StrEnum):
    NONE = "none"
    EMPTY = "empty"
    LEGACY_FONT = "legacy_font"  # Bijoy and similar: Latin codes drawn as Bengali
    BROKEN_ORDER = "broken_order"  # letters stored in drawing order
    UNMAPPED = "unmapped"  # characters with no Unicode value
    GARBLED = "garbled"  # an earlier OCR in the wrong language


@dataclass(frozen=True, slots=True)
class TextQuality:
    problem: TextProblem
    characters: int

    @property
    def usable(self) -> bool:
        return self.problem is TextProblem.NONE


_LEGACY_FONT = re.compile(
    r"(?<!O)MJ(?:$|[^a-z])|sutonny(?!omj)|adarshalipi|boishakhi|proshika|lekhoni|"
    r"bijoy(?!.*unicode)|sulekha(?!.*unicode)",
    re.IGNORECASE,
)
_UNICODE_FONT = re.compile(r"OMJ|unicode|solaiman|nikosh(?!.*mj)|kalpurush|siyam", re.IGNORECASE)
_LEGACY_MARKS = set("†‡©¨ª«¯¶³¤§º»¼½¾¿×ÿÖÕÔÓÒÑÐÏÎÍÌËÊÉÈÇÆÅÄÃÂÁÀ™šŠœŒ¡¢£¥¦¬®°±²µ·¸¹")
_DEPENDENT = re.compile(f"[{_VOWEL_SIGNS}{HASANTA}]")
_BAD_VOWEL = re.compile(
    f"(?:^|[^{_CONSONANTS}{NUKTA}{ZWJ}{ZWNJ}{HASANTA}])[{_VOWEL_SIGNS}]"
    f"|(?:^|[^{_LETTERS}{NUKTA}{ZWJ}{ZWNJ}]){HASANTA}"
)
_VOWEL_LETTER = re.compile("[aeiouyAEIOUY]")


def is_legacy_font(name: str) -> bool:
    """True for pre-Unicode Bengali fonts such as SutonnyMJ."""
    name = name.split("+", 1)[-1]
    return bool(_LEGACY_FONT.search(name)) and not _UNICODE_FONT.search(name)


def _looks_garbled(text: str) -> bool:
    """Spot text an English-only OCR produced from a Bengali page."""
    words = [w for w in re.split(r"\s+", text) if len(w) >= 3]
    if len(words) < 12:
        return False
    good = 0
    for word in words:
        core = word.strip(".,;:!?()[]{}'\"“”‘’—–-")
        if _BENGALI.search(core):
            good += not _BAD_VOWEL.search(core)
        elif core.isdigit() or re.fullmatch(r"[\d.,/:%-]+", core):
            good += 1
        else:
            letters = sum(ch.isalpha() for ch in core)
            mixed_case = re.search(r"[a-z][A-Z]", core) is not None
            good += bool(core) and letters / len(core) > 0.85 and bool(_VOWEL_LETTER.search(core)) and not mixed_case
    return good / len(words) < 0.5


def assess_text(text: str, fonts: Iterable[str] = (), *, from_scan: bool = False) -> TextQuality:
    """Decide whether text stored in a PDF page can be kept as it is.

    ``from_scan`` marks an invisible text layer over a page image, which only
    an earlier OCR run can have produced.
    """
    text = normalize(text)
    solid = [ch for ch in text if not ch.isspace()]
    count = len(solid)
    if count == 0:
        return TextQuality(TextProblem.EMPTY, 0)

    unmapped = sum(ch == "\ufffd" or unicodedata.category(ch) in ("Co", "Cn", "Cc") for ch in solid)
    if unmapped >= 3 and unmapped / count > 0.03:
        return TextQuality(TextProblem.UNMAPPED, count)

    bengali = len(_BENGALI.findall(text))
    if bengali < count * 0.1:
        marks = sum(ch in _LEGACY_MARKS for ch in solid)
        legacy_font = any(is_legacy_font(name) for name in fonts)
        if (legacy_font and marks >= 2) or (marks >= 8 and marks / count > 0.05):
            return TextQuality(TextProblem.LEGACY_FONT, count)

    dependent = len(_DEPENDENT.findall(text))
    if dependent >= 10:
        broken = len(_BAD_VOWEL.findall(text))
        if broken >= 3 and broken / dependent > 0.04:
            return TextQuality(TextProblem.BROKEN_ORDER, count)

    if from_scan and _looks_garbled(text):
        return TextQuality(TextProblem.GARBLED, count)
    return TextQuality(TextProblem.NONE, count)
