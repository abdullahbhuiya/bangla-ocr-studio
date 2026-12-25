# The second reading model

`app/resources/reading/ben_plus.traineddata` reads Bengali pages a second time, next to the official model. This folder
holds everything needed to make it again.

## Why it exists

Tesseract's official Bengali model cannot write four letters: ঐ, ঔ, ঋ and ঊ are missing from its alphabet, in all three
official editions (standard, fast and best). ঐতিহাসিক becomes এতিহাসিক, ঋণ becomes খণ. The model also asks the English
model for help, which turns some Bengali words into Latin letters.

`ben_plus` knows the four letters and never loads the English model. It cannot read English, so the program always reads
with the official models first and compares the two results word by word (`app/ocr/second_reading.py`).

## What it was made from

| Part | Source | Licence |
|---|---|---|
| Starting point | `ben.traineddata` from [tessdata_best](https://github.com/tesseract-ocr/tessdata_best) | Apache 2.0 |
| Text, word lists, script data | [langdata_lstm](https://github.com/tesseract-ocr/langdata_lstm) | Apache 2.0 |
| Words with the four letters | `make_text.py`, written for this program | AGPL 3.0 or later |
| 14 fonts for the training images | `fonts.txt`; all are free fonts (OFL or GPL) | not part of the model |

Nothing else was used for training: no scanned books and no users' documents.

`bengali_words.txt.xz` and `english_words.txt.xz` hold the word forms in the training texts of `langdata_lstm`, with the
number of times each Bengali form occurs. `make_word_lists.py` writes them.

## How to make it again

```bash
sudo apt install tesseract-ocr libtesseract-dev fonts-beng-extra fonts-lohit-beng-bengali fonts-freefont-ttf
./train.sh
```

The head of `train.sh` lists the files that must be downloaded first. On two processor cores the whole run takes about
three hours. Copy the new `ben_plus.traineddata` to `app/resources/reading/`, raise `MODEL_VERSION` in
`app/ocr/second_reading.py`, and run the tests.

## How well it works

Wrong characters per 100, measured on the text file that the packaged Windows program writes. None of these pages was used for
training. The first three scans and the font pages were looked at while the rules for choosing between the two readings
were written. The last two scans were added when the rules were nearly finished; two small rules came after them.

| Page | Official model alone | Both models |
|---|---:|---:|
| Government book of historical documents, scanned at 110 dpi | 3.02 | 0.40 |
| Book printed in 1936 | 6.03 | 5.02 |
| Book printed in 1965, Linotype | 19.17 | 8.35 |
| Book printed in 1930 | 8.74 | 5.11 |
| Book printed in 1941, with English passages | 10.63 | 6.21 |
| Font Mina, clean / soft / poor print | 8.36 / 9.10 / 8.27 | 1.49 / 1.39 / 1.11 |
| Font Tiro Bangla, clean / soft / poor print | 4.09 / 4.41 / 4.13 | 0.19 / 0.28 / 0.28 |

The font pages contain the four letters far more often than ordinary text does, so the gain on them is larger than on an
average page. Clean pages without these letters were already read almost without mistakes by the official model.

## What it cannot do

- ৳ (the taka sign) is in neither model.
- Old spellings with double consonants, such as কর্ম্মচারী, are often written the modern way: কর্মচারী.
- Handwriting.
