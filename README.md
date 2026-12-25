# Bangla OCR Studio

Turns scanned Bengali and English documents into searchable PDF, plain text, Markdown and Word files. It is a desktop program for Windows 10 and 11 (64-bit) and works without the internet.

**বাংলায়:** স্ক্যান করা বাংলা ও ইংরেজি নথি থেকে সার্চ করা যায় এমন PDF, সাধারণ টেক্সট, মার্কডাউন ও ওয়ার্ড ফাইল বানানোর প্রোগ্রাম। Windows 10 ও 11-এ চলে, OCR-এর জন্য ইন্টারনেট লাগে না।
[ইনস্টলার নামান](https://github.com/abdullahbhuiya/bangla-ocr-studio/releases/latest/download/BanglaOCRStudio_Setup_x64.exe) | [ব্যবহার নির্দেশিকা (PDF)](docs/BanglaOCRStudio_Manual_bn.pdf)

![The program after reading four documents](docs/manual/images/finished.png)

## What it does

- Reads PDF, PNG, JPG, TIFF and BMP, one by one or whole folders at once.
- Smart OCR keeps pages that already have good text and reads only the rest. PDFs made with Bijoy fonts are recognised as unreadable text and read again. Force OCR reads every page.
- Reads Bengali pages with two models. The official Tesseract model has never seen ঐ, ঔ, ঋ and ঊ, so words such as ঐতিহাসিক and ঋণ always came out wrong. The second model knows them.
- Turns sideways pages, evens out shadows and reads crooked pages, without changing the page image in the PDF.
- Never changes or overwrites the original file.
- Updates itself and each of its parts when you press a button, with signed packages, and goes back if something fails. New versions of Tesseract, OCRmyPDF and the other parts are built, tested and published here automatically every week.

## Install

Download `BanglaOCRStudio_Setup_x64.exe` from the [latest release](https://github.com/abdullahbhuiya/bangla-ocr-studio/releases/latest) and run it. Administrator rights, Python, Tesseract, OCRmyPDF and Ghostscript are not needed. The portable ZIP works from any folder.

Windows may show "Windows protected your PC", because the installer has no paid code-signing certificate. Compare its SHA-256 checksum with the one in `build-report.md` of the same release, then choose **More info → Run anyway**.

## Command line

```
BanglaOCRWorker.exe run scan.pdf photo.jpg --output D:\Results --formats pdf,docx
BanglaOCRWorker.exe self-test --report D:\Results\self-test
```

## Accuracy

Share of wrong characters in the text file, measured on the pages described in [docs/TEST_REPORT.md](docs/TEST_REPORT.md):

| Page | Official model alone | This program |
|---|---:|---:|
| Clean modern print, scanned or photographed | 0.0–1.0 % | 0.0 % |
| Two modern fonts that the second model never saw, clean to poor print | 4.1–9.1 % | 0.2–1.5 % |
| Government book, scanned at 110 dpi | 3.0 % | 0.4 % |
| Books from 1930, 1936 and 1941 | 6.0–10.6 % | 5.0–6.2 % |
| Book from 1965, Linotype | 19.2 % | 8.3 % |

Handwriting and the ৳ sign are not supported. The text of old books needs proofreading.

## Build it yourself

`build_windows.bat` on 64-bit Windows downloads the pinned tools, checks their checksums, and creates the installer in `dist\`. See [docs/BUILDING.md](docs/BUILDING.md).

| Folder | Contents |
|---|---|
| `app/` | The program. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains it |
| `installer/` | PyInstaller and Inno Setup configuration |
| `scripts/` | Build steps |
| `publisher/`, `.github/workflows/` | Signed updates and the weekly automatic update. See [UPDATE_RELEASE_GUIDE.md](UPDATE_RELEASE_GUIDE.md) |
| `training/` | How the second Bengali model was made |
| `tests/` | Automated tests with sample documents, and a kit that tests the installer on a clean computer |

## Licence

Copyright (C) 2026 Bangla OCR Studio project. Free software under the [GNU Affero General Public License, version 3 or later](LICENSE). The licence follows from PyMuPDF, which is included. If you pass on a changed version, you must offer its source code under the same licence.

Tesseract, OCRmyPDF, Qt and the other included software keep their own licences. Every copy of the program lists them in `THIRD_PARTY_NOTICES.txt`, with the full texts in `LICENSES`. Each build collects them again for the versions that it contains (`scripts/licenses.py`).
