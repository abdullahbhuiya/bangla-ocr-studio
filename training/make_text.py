"""Write text lines that contain ঐ, ঔ, ঋ and ঊ often enough to learn them.

    python make_text.py langdata/ben/ben.training_text 800 text_1.txt 101

Google's training text has no word with these letters. This mixes such words
into slices of that text. About a third of the lines stay as they are.
"""

from __future__ import annotations

import random
import sys
import unicodedata

# stem: endings it is written with
WORDS = {
    "ঐক্য": "- র ের ে বদ্ধ বদ্ধভাবে মত জোট সাধন", "ঐকমত্য": "- ের ে", "ঐতিহ্য": "- র ের কে বাহী গত মণ্ডিত সমৃদ্ধ",
    "ঐতিহাসিক": "- ভাবে দের েরা কাল", "ঐচ্ছিক": "- ভাবে", "ঐশ্বর্য": "- ের শালী ময়", "ঐকান্তিক": "- ভাবে তা তার",
    "ঐ": "- - - - - - - - - - - - - - সব দিন সময়", "ঐকিক": "-", "ঐহিক": "-", "ঐশী": "-", "ঐশ্বরিক": "-", "ঐকতান": "- ে",
    "ঐরাবত": "- ের", "ঐন্দ্রজালিক": "-", "ঐশ্লামিক": "-",
    "ঔষধ": "- ের পত্র ালয় ে ি শিল্প গুলো", "ঔপনিবেশিক": "- তা তার তাবাদ শাসন আমলে", "ঔপন্যাসিক": "- ের দের",
    "ঔদ্ধত্য": "- পূর্ণ", "ঔদার্য": "- ের", "ঔচিত্য": "- বোধ ের", "ঔৎসুক্য": "- ের", "ঔদাসীন্য": "- ের", "ঔজ্জ্বল্য": "- ে",
    "ঔরস": "জাত ে", "ঔপচারিক": "- তা", "ঔপনিষদিক": "-",
    "ঋণ": "- ের খেলাপি গ্রহীতা দাতা গ্রস্ত পত্র ে মুক্ত চুক্তি ভার", "ঋতু": "- র তে চক্র রাজ পরিবর্তন কালীন", "ঋণী": "-",
    "ঋষি": "- র দের", "ঋগ্বেদ": "- ের ে", "ঋজু": "- তা ভাবে", "ঋদ্ধ": "-", "ঋত্বিক": "- ের", "ঋক্ষ": "-", "ঋণাত্মক": "-", "ঋ": "-",
    "ঊর্ধ্ব": "- ে তন মুখী গতি সীমা গামী লোক", "ঊনবিংশ": "-", "ঊনসত্তর": "- ের", "ঊনিশ": "-", "ঊষা": "- র কালে",
    "ঊর্মি": "- মালা", "ঊরু": "- র", "ঊষর": "-", "ঊহ্য": "-", "ঊন": "-", "ঊনআশি": "-",
}  # fmt: skip


def main(source: str, count: int, target: str, seed: int) -> None:
    chance = random.Random(seed)
    words = [
        unicodedata.normalize("NFC", stem + ending.replace("-", ""))
        for stem, endings in WORDS.items()
        for ending in endings.split()
    ]
    with open(source, encoding="utf-8") as stream:
        corpus = [
            unicodedata.normalize("NFC", w) for w in stream.read().split()
            if "\u0980" <= w[0] <= "\u09ff" or chance.random() < 0.35
        ]  # fmt: skip
    lines = []
    for _ in range(count):
        start = chance.randrange(len(corpus) - 20)
        line = corpus[start : start + chance.randint(5, 9)]
        if chance.random() >= 0.35:
            for _ in range(chance.choice([1, 1, 2, 2, 3])):
                word = chance.choice(words)
                if chance.random() < 0.15:
                    word += chance.choice([",", "।", "?", ";"])
                line.insert(chance.randint(0, len(line)), word)
        text = " ".join(line)
        lines.append(text if len(text) < 95 else text[:95].rsplit(" ", 1)[0])
    with open(target, "w", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4]))
