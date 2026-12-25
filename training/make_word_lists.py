"""Make the word lists in app/resources/reading from Tesseract's language data.

    python make_word_lists.py langdata

Uses ben/ben.training_text, ben/ben.wordlist and eng/eng.wordlist of
https://github.com/tesseract-ocr/langdata_lstm (Apache-2.0).
"""

from __future__ import annotations

import collections
import lzma
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.bengali import normalize

EDGES = "।,;:!?()[]{}'\"“”‘’—–-./|৷॥…*•০১২৩৪৫৬৭৮৯0123456789%"
WORD = re.compile("[\u0981-\u0983\u0985-\u09b9\u09bc-\u09ce\u09d7\u09dc-\u09df\u200c\u200d-]+")
TARGET = ROOT / "app" / "resources" / "reading"


def save(name: str, lines: list[str]) -> None:
    data = ("\n".join(lines) + "\n").encode("utf-8")
    (TARGET / name).write_bytes(lzma.compress(data, preset=9 | lzma.PRESET_EXTREME))
    print(f"{name}: {len(lines)} words")


def main(folder: Path) -> None:
    counts: collections.Counter[str] = collections.Counter()
    with (folder / "ben" / "ben.training_text").open(encoding="utf-8") as stream:
        for line in stream:
            for word in normalize(line).split():
                word = word.strip(EDGES)
                if len(word) > 1 and WORD.fullmatch(word):
                    counts[word] += 1
    words = {word: number for word, number in counts.items() if number >= 2}
    for line in (folder / "ben" / "ben.wordlist").read_text(encoding="utf-8").splitlines():
        word = normalize(line.strip())
        if len(word) > 1 and re.fullmatch("[\u0980-\u09ff\u200c\u200d-]+", word):
            words.setdefault(word, 1)
    save("bengali_words.txt.xz", [f"{word} {number}" for word, number in sorted(words.items())])

    english = set()  # the list is sorted by frequency; short entries further down are mostly noise
    limits = {1: 400, 2: 400, 3: 4000}
    for rank, line in enumerate((folder / "eng" / "eng.wordlist").read_text(encoding="utf-8").splitlines()):
        word = line.strip().lower()
        if re.fullmatch("[a-z][a-z'’-]*", word) and rank < limits.get(len(word), 120_000):
            english.add(word)
    save("english_words.txt.xz", sorted(english))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
