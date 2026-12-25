"""Read Bengali pages with two models and keep the better word.

The official Bengali model has never seen ঐ, ঔ, ঋ or ঊ, and it consults the
English model, which turns some Bengali words into Latin letters. The second
model was trained further from the official one. It knows the four letters and
no English. Both read the page; for each word the reading wins that is a real
word, or else the one its model is more certain of.

How the second model was made is described in training/README.md.
"""

from __future__ import annotations

import logging
import math
import re
import subprocess
from dataclasses import replace
from pathlib import Path

from app.core import lexicon
from app.core.bengali import DANDA, clean_ocr_word, has_bengali, to_bengali_digits
from app.core.workspace import plain_copy
from app.ocr import tesseract
from app.ocr.hocr import Reading, Word, read
from app.paths import Layout, resources_dir

log = logging.getLogger("app.ocr")

MODEL = "ben_plus"
MODEL_VERSION = "1.0"
_MOSTLY_BENGALI = 0.4
_REAL_WORD = 1.0
_TRUST_SECOND = 0.1  # it makes fewer mistakes in Bengali
_LATIN = re.compile("[A-Za-z]")
_BENGALI_LETTER = re.compile("[\u0985-\u09b9\u09ce\u09dc-\u09df]")
_MIXED_NUMBER = re.compile("(?=.*[০-৯])(?=.*[0-9])[০-৯0-9.,/:।%-]+")
_IMPOSSIBLE = re.compile(
    "(?:^|[^\u0995-\u09b9\u09ce\u09dc\u09dd\u09df\u09bc\u200c\u200d\u09cd])[\u09be-\u09cc]"  # sign without a letter
    "|\u09cd(?=[^\u0995-\u09b9\u09dc-\u09df\u200c\u200d])"  # half letter without the other half
    "|[\u09be-\u09cc]{2}"
    "|[A-Za-z0-9][\u0985-\u09cd]"
    "|[\u0985-\u09df][A-Za-z0-9'\"!:;|°*~^`=+<>&@#$£©®«»](?=[\u0980-\u09ff])"
)


def available() -> bool:
    return (resources_dir() / "reading" / f"{MODEL}.traineddata").is_file()


def is_wanted(reading: Reading) -> bool:
    """True for pages that are at least partly Bengali."""
    bengali = latin = 0
    for line in reading.lines:
        for word in line.words:
            if has_bengali(word.text):
                bengali += 1
            elif _LATIN.search(word.text):
                latin += 1
    return bengali >= 3 and bengali / (bengali + latin) >= _MOSTLY_BENGALI


def read_again(image: Path, layout: Layout, timeout: float) -> Reading | None:
    """Read the page with the second model. Failure only means less accuracy."""
    models = plain_copy(resources_dir() / "reading", layout)
    arguments = [str(image), "stdout", "--tessdata-dir", str(models), "-l", MODEL, "--oem", "1"]
    arguments += ["-c", "tessedit_create_hocr=1", "-c", "tessedit_create_txt=0"]
    try:
        result = tesseract.run(layout, arguments, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        log.warning("The second reading of %s failed", image.name, exc_info=True)
        return None
    if result.returncode or not result.stdout:
        log.warning("The second reading of %s failed: %s", image.name, result.stderr.decode("utf-8", "replace")[-300:])
        return None
    return read(result.stdout)


def _tidy(text: str) -> str:
    word = clean_ocr_word(text).replace("\u09f7", DANDA)  # an old currency sign that looks like a full stop
    if len(word) > 1 and word[-1] in "[]" and has_bengali(word) and lexicon.is_known(word[:-1] + "া"):
        word = word[:-1] + "া"
    if _MIXED_NUMBER.fullmatch(word):
        word = to_bengali_digits(word)
    return lexicon.restore_a_sign(word) if DANDA in word else word


def _merit(text: str, confidence: float) -> float:
    """How believable one reading of a word is, in a mostly Bengali text."""
    score = confidence / 100
    core = lexicon.split_edges(text)[1]
    if not core:
        return score
    if has_bengali(core):
        if lexicon.is_known(text):
            return score + _REAL_WORD + 0.06 * math.log10(1 + lexicon.bengali_words().get(core, 0))
        return score - (0.4 if _IMPOSSIBLE.search(core) else 0.0)
    if _LATIN.search(core):
        # Bengali letters under their common line look like Latin capitals to the English model.
        capitals = len(core) > 1 and core.isupper()
        if confidence >= (85 if capitals else 60) and lexicon.is_english(text):
            return score + 0.8
        if confidence >= 90 and re.fullmatch("[A-Z]{2,7}s?", core):
            return score + 0.6
        return score - 0.5
    if core.isascii() and any(ch.isdigit() for ch in core):
        return score + (0.4 if confidence >= 80 else -0.2)
    return score - 0.3


def _average_merit(words: list[Word]) -> float:
    total = sum(max(1, len(word.text)) for word in words)
    merit = sum(_merit(word.text, word.confidence) * max(1, len(word.text)) for word in words) / total
    text = "".join(word.text for word in words)
    torn = 0.12 * (len(words) - 1)  # one long real word is likelier than two short ones
    odd = 0.15 * sum((opening in text) != (closing in text) for opening, closing in ("()", "[]"))
    return merit - torn - odd


def _share_space(a: Word, b: Word) -> bool:
    shared = min(a.box[2], b.box[2]) - max(a.box[0], b.box[0])
    return shared > 0.5 * min(a.box[2] - a.box[0], b.box[2] - b.box[0])


def _groups(first: list[Word], second: list[Word]) -> list[tuple[list[int], list[int]]]:
    """Match the words of both readings by where they are printed."""
    groups: list[tuple[list[int], list[int]]] = []
    for i, word in enumerate(first):
        matches = {j for j, other in enumerate(second) if _share_space(word, other)}
        joined = [group for group in groups if matches & set(group[1])]
        merged = ([i], sorted(matches.union(*(group[1] for group in joined))))
        for group in joined:
            merged[0][:0] = group[0]
            groups.remove(group)
        groups.append((sorted(merged[0]), merged[1]))
    return groups


def _choose(first: list[Word], second: list[Word]) -> list[str]:
    """Decide between two readings of the same stretch of a line."""
    first, second = ([replace(w, text=lexicon.restore_rare_letter(w.text)) for w in words] for words in (first, second))
    if any(lexicon.RARE_LETTERS.search(word.text) for word in second):  # letters that the first model cannot write
        joined = lexicon.restore_rare_letter("".join(word.text for word in second))
        if len(second) > 1 and lexicon.RARE_LETTERS.search(joined) and lexicon.is_known(joined):
            return [joined]
        if all(lexicon.is_known(word.text) for word in second if lexicon.RARE_LETTERS.search(word.text)):
            if max(word.confidence for word in second) >= 40:
                return [word.text for word in second]
        elif _average_merit(first) >= _average_merit(second) - 0.6:
            return [word.text for word in first]
    if all(lexicon.is_english(word.text) for word in first) and min(word.confidence for word in first) >= 40:
        if not any(_BENGALI_LETTER.search(word.text) for word in second):  # it sees digits in English words
            return [word.text for word in first]
    better = first if _average_merit(first) > _average_merit(second) + _TRUST_SECOND else second
    return [word.text for word in better]


def _repair_line(words: list[str]) -> list[str]:
    """Join a rare letter that was read as a word of its own, then repair single words."""
    words = list(words)
    for index in range(len(words) - 1):
        if not words[index] or not words[index + 1] or len(lexicon.split_edges(words[index])[1]) > 2:
            continue
        if lexicon.is_known(words[index + 1]):
            continue
        joined = lexicon.restore_rare_letter(words[index] + words[index + 1])
        if lexicon.RARE_LETTERS.search(joined) and lexicon.is_known(joined):
            words[index], words[index + 1] = joined, ""
    return [
        " ".join(lexicon.restore_i_sign(lexicon.restore_rare_letter(part)) for part in word.split(" ")) for word in words
    ]


def combine(first: Reading, second: Reading | None) -> list[list[str]]:
    """The final spelling for every word of the first reading, in its order.

    A place keeps its position in the PDF. It holds several words if the second
    reading separates what the first one joined, and none if it was merged into
    the place before it.
    """
    result = []
    for line in first.lines:
        words = [Word(_tidy(w.text), w.box, w.confidence) for w in line.words]
        others = []
        if second is not None:
            top, bottom = line.box[1], line.box[3]
            for other in second.lines:
                height = min(bottom - top, other.box[3] - other.box[1])
                if min(bottom, other.box[3]) - max(top, other.box[1]) > 0.6 * height:
                    others += [Word(_tidy(w.text), w.box, w.confidence) for w in other.words]
        texts = [word.text for word in words]
        for mine, theirs in _groups(words, others) if others else []:
            if not theirs:  # a speck of dirt, if it is not a proper word either
                for index in mine:
                    if words[index].confidence < 50 and not any(ch.isdigit() or has_bengali(ch) for ch in texts[index]):
                        texts[index] = ""
                continue
            chosen = _choose([words[i] for i in mine], [others[j] for j in theirs])
            if len(chosen) != len(mine):
                chosen = [" ".join(chosen)] + [""] * (len(mine) - 1)
            for index, text in zip(mine, chosen):
                texts[index] = text
        result.append(_repair_line(texts))
    return result
