"""Which Bengali and English words are real, and repairs that need to know.

The Bengali list holds the word forms of the text that Google published with
Tesseract's Bengali model. That text has no word with ঐ, ঔ, ঋ or ঊ, so words
with these letters are recognised by their stems instead.
"""

from __future__ import annotations

import lzma
import re
from functools import lru_cache

from app.core.bengali import DANDA, HASANTA, normalize
from app.paths import resources_dir

PUNCTUATION = "।॥,;:!?()[]{}'\"“”‘’—–-./|…*•%"
RARE_LETTERS = re.compile("[ঐঔঋঊ]")
_CONSONANT = re.compile("[\u0995-\u09b9\u09dc-\u09df]")
_SIGN = re.compile("[\u09be-\u09cc]")
_EDGES = re.compile(f"^([{re.escape(PUNCTUATION)}]*)(.*?)([{re.escape(PUNCTUATION)}]*)$", re.DOTALL)
_NUMBER = re.compile("[০-৯]+(?:[.,/:–-][০-৯]+)*(?:টি|টা|তম|ম|য়|শে|ই|র|এর|জন|টির)?")

_ENDINGS = """
র ের কে তে য় ে রা েরা দের টি টা টির টার গুলো গুলি গুলোর গুলির গুলোকে গুলোতে ও ই ভাবে সহ খানি খানা মাত্র জন হীন মূলক
ভিত্তিক সমূহ সমূহের বৃন্দ বর্গ শীল কারী কারীর কারীদের যোগ্য গত ময় বাদ বাদী তা তার ত্ব ত্বের পূর্ণ
""".split()
_STEMS = """
ঐক্য ঐকমত্য ঐতিহ্য ঐতিহাসিক ঐচ্ছিক ঐশ্বর্য ঐশ্বর্য্য ঐশ্বরিক ঐশী ঐকান্তিক ঐকিক ঐহিক ঐকতান ঐক্যতান ঐরাবত ঐন্দ্রজালিক
ঐন্দ্রিলা ঐকাহিক ঔষধ ঔষধি ঔষধালয় ঔপনিবেশিক ঔপন্যাসিক ঔদ্ধত্য ঔদার্য ঔদার্য্য ঔচিত্য ঔৎসুক্য ঔদাসীন্য ঔদাস্য ঔজ্জ্বল্য
ঔরস ঔপচারিক ঔপনিষদিক ঔপম্য ঔদরিক ঔরঙ্গজেব ঔরঙ্গাবাদ ঋণ ঋতু ঋণী ঋষি ঋগ্বেদ ঋজু ঋদ্ধ ঋদ্ধি ঋত্বিক ঋণাত্মক ঋষভ
ঋতুমতী ঋতুপর্ণ ঋগ্বেদীয় ঊর্ধ্ব ঊর্দ্ধ ঊর্ধ ঊনবিংশ ঊনসত্তর ঊনিশ ঊষা ঊর্মি ঊর্ম্মি ঊরু ঊষর ঊহ্য ঊন ঊনপঞ্চাশ ঊনচল্লিশ
ঊনত্রিশ ঊনআশি ঊনষাট ঊর্বশী ঊর্ণনাভ ঊর্ণা ঊনবিংশতি
""".split()
# What may be written together with ঐ (that).
_AFTER_THAT = "সব সকল দিন দিনই সময় সময়ে সময়ের রূপ রূপে খানে খানেই স্থানে টি টা টির টার গুলো গুলি জন্য যে"
ENDINGS = frozenset(normalize(ending) for ending in _ENDINGS)
_THAT = frozenset({"ঐ", *("ঐ" + normalize(rest) for rest in _AFTER_THAT.split())})
STEMS = tuple(sorted({normalize(stem) for stem in _STEMS}, key=len, reverse=True))
# What the official model prints in place of the letters that it does not know.
_MISREAD = re.compile("^[^\u0980-\u09ff]*[এওঐঔঞখঝউভগষ৩৫২ঁাু'’\"/|\\\\()০-৯0-9A-Za-z&@©.:;°*]{0,4}$")
_LOAN = re.compile("^(কৃষি|ক্ষুদ্র|গৃহ|শিক্ষা|শিল্প|ব্যাংক|বৈদেশিক|খেলাপি)্?ণ(ের|ে|)$")  # the letter is missing altogether
_SWAPPED = {"ঐ": "ঔ", "ঔ": "ঐ"}


def _load(name: str) -> str:
    return lzma.decompress((resources_dir() / "reading" / name).read_bytes()).decode("utf-8")


@lru_cache(maxsize=1)
def bengali_words() -> dict[str, int]:
    """Word forms and how often they occur."""
    words = {}
    for line in _load("bengali_words.txt.xz").splitlines():
        word, _, number = line.partition(" ")
        words[word] = int(number)
    words.setdefault("ও", 1)
    words.setdefault("এ", 1)
    return words


@lru_cache(maxsize=1)
def english_words() -> frozenset[str]:
    return frozenset(_load("english_words.txt.xz").split())


def split_edges(word: str) -> tuple[str, str, str]:
    """Punctuation before the word, the word, punctuation after it."""
    before, core, after = _EDGES.match(word).groups()  # type: ignore[union-attr]
    return before, core, after


def _has_known_stem(word: str) -> bool:
    """For words that begin with one of the rare letters."""
    if word in _THAT:
        return True
    words = bengali_words()
    for stem in STEMS:
        if not word.startswith(stem):
            continue
        rest = word[len(stem) :]
        if not rest or rest in ENDINGS or rest in words:
            return True
        if len(stem) >= 5 and len(rest) <= 9 and _CONSONANT.match(rest):
            return True
        if any(rest.endswith(e) and (rest[: -len(e)] in words or rest[: -len(e)] in ENDINGS) for e in ENDINGS):
            return True
    return False


@lru_cache(maxsize=50_000)
def is_known(word: str) -> bool:
    """True for a real Bengali word or number, with or without punctuation."""
    core = split_edges(word)[1]
    if not core or _NUMBER.fullmatch(core):
        return True
    if "-" in core or "—" in core:
        return all(is_known(part) for part in re.split("[-—]+", core) if part)
    words = bengali_words()
    rare = RARE_LETTERS.search(core)
    if rare:
        first, rest = core[: rare.start()], core[rare.start() :]
        return (not first or first in words) and _has_known_stem(rest)
    return core in words or any(
        len(core) - len(ending) >= 2 and core.endswith(ending) and core[: -len(ending)] in words for ending in ENDINGS
    )


def is_english(word: str) -> bool:
    parts = [part for part in re.split("[-/.]+", split_edges(word)[1].lower()) if part]
    return bool(parts) and all(part in english_words() for part in parts)


def restore_rare_letter(word: str) -> str:
    """Put back ঐ, ঔ, ঋ or ঊ where the rest of the word leaves no doubt."""
    before, core, after = split_edges(word)
    if len(core) < 2 or is_known(core):
        return word
    core = _LOAN.sub(r"\1ঋণ\2", core.replace("র্ধব", "র্ধ্ব"))  # ঊর্ধ্ব
    if core[0] in _SWAPPED and _has_known_stem(_SWAPPED[core[0]] + core[1:]):
        return before + _SWAPPED[core[0]] + core[1:] + after
    for stem in STEMS:
        position = core.find(stem[1:]) if len(stem) >= 3 else -1
        if (0 if len(stem) >= 6 else 1) <= position <= 4 and _MISREAD.match(core[:position]):
            candidate = stem + core[position + len(stem) - 1 :]
            if _has_known_stem(candidate):
                return candidate + after
    for pattern in ("^(?:খ|ঝ|ষ|গ)['ঁা]?(?=ণ|তু|ষি)", "(?<=.)[খঝ]'?(?=ণ)"):
        candidate = re.sub(pattern, "ঋ", core, count=1)
        if candidate != core and is_known(candidate):
            return before + candidate + after
    return before + core + after if is_known(core) else word


def restore_a_sign(word: str) -> str:
    """Repair a faint আ-কার that was read as a full stop: ইত্য।দি, যাত্র।"""
    before, core, after = split_edges(word)
    if DANDA in core:
        whole = normalize(core.replace(DANDA, "া"))
        core = whole if is_known(whole) else core
    if after.startswith(DANDA) and core and not is_known(core):
        whole = normalize(core + "া")
        last = whole.rsplit("-", 1)[-1]
        if last in bengali_words() or last.endswith("গুলো"):  # old verbs such as আসিত are not in the list
            core, after = whole, after[1:]
    return before + core + after


def restore_i_sign(word: str) -> str:
    """Repair old Linotype print, where the curl of ি stands apart.

    Tesseract reads the curl as chandrabindu and the stem as আ-কার, so that
    করিয়া becomes কাঁরয়া. Only unknown words that turn into a clearly more
    likely real one are changed.
    """
    before, core, after = split_edges(word)
    if "ঁ" not in core or is_known(core):
        return word
    found: set[str] = set()

    def explore(text: str, start: int, changed: bool) -> None:
        curl = text.find("ঁ", start)
        if curl < 0:
            if changed and is_known(text):
                found.add(text)
            return
        if curl + 1 < len(text) and _CONSONANT.match(text[curl + 1]):
            end = curl + 2
            while end + 1 < len(text) and text[end] == HASANTA:
                end += 2
            cluster, rest = text[curl + 1 : end], text[end:]
            if not _SIGN.match(rest):
                previous = text[curl - 1] if curl else ""
                if previous == "া":
                    explore(text[: curl - 1] + cluster + "ি" + rest, curl, True)
                elif previous == "আ":
                    explore(text[: curl - 1] + "অ" + cluster + "ি" + rest, curl, True)
                explore(text[:curl] + cluster + "ি" + rest, curl, True)
        explore(text, curl + 1, changed)

    explore(core, 0, False)
    words = bengali_words()
    ranked = sorted(found, key=lambda text: -words.get(text, 0))
    if not ranked or (len(ranked) > 1 and words.get(ranked[0], 0) < 5 * max(1, words.get(ranked[1], 0))):
        return word
    return before + ranked[0] + after


