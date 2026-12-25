# How the program is built

## Three programs

| Program | Job |
|---|---|
| `BanglaOCRStudio.exe` | The window. It never opens a document itself, so a damaged file cannot take it down |
| `BanglaOCRWorker.exe` | Reads documents. The window starts it and talks to it with lines of JSON. It is also the command line |
| `updater\BanglaOCRUpdater.exe` | Replaces the program while it is closed. It uses only Python's standard library |

If the user cancels, the worker process ends at once and takes Tesseract with it (a Windows job object guarantees that). Finished files stay, unfinished ones are removed.

## Parts that can be updated alone

```
BanglaOCRStudio\
    BanglaOCRStudio.exe, BanglaOCRWorker.exe, _internal\, updater\    the program
    app_config.json              where updates and source code are
    component-registry.json      version of every part, and which versions fit together
    components\
        tesseract\               official Windows build, only the DLLs it needs
        tessdata\                ben, eng and osd from tessdata_best
        ocr-pipeline\            OCRmyPDF and its libraries, as ordinary Python folders
        pdf-engine\              pypdfium2 and PyMuPDF
        fonts\                   Noto Sans Bengali
```

PyInstaller would normally freeze OCRmyPDF into the program. Here it stays outside, so that a new OCRmyPDF is a small download. The program file contains the whole Python standard library, because a later version of a part may need a module that today's version does not.

`%APPDATA%\BanglaOCRStudio` holds settings and history, `%LOCALAPPDATA%\BanglaOCRStudio` holds logs, temporary files and downloads. The portable version keeps both in its own `UserData` folder.

## One document, step by step

1. `app/pdf/images.py` puts images into a PDF without changing their pixels.
2. `app/pdf/inspect.py` decides for every page: keep its text, read it, or read only around printed text. Text in Bijoy fonts, in broken order, without Unicode values, or left by an English-only OCR counts as unusable.
3. `app/pdf/searchable.py` hands the pages that need work to OCRmyPDF and puts them back into the original file. Bookmarks, links, tags and forms survive.
4. `app/ocr/engine_plugin.py` is an OCRmyPDF plugin. It improves the picture for reading only (`preprocess.py`), finds the direction of sideways Bengali pages, runs Tesseract and collects the words.
5. `app/ocr/second_reading.py` reads Bengali pages again with the second model and keeps the better word at each place. `app/core/lexicon.py` knows which words are real.
6. `app/ocr/text_layer.py` writes the corrected words into the invisible text of the PDF, so the PDF and the text file always agree.
7. `app/core/paragraphs.py` and `app/exporters/` build paragraphs and headings and write TXT, MD and DOCX.
8. `app/workers/pipeline.py` writes everything to temporary names and renames it at the end. There are never half-finished results.

## Choices worth knowing

- **Tesseract's own text layer** (`pdf_renderer="sandwich"`). OCRmyPDF's newer renderer splits Bengali words when they are copied or searched.
- **pypdfium2 draws pages.** Ghostscript is not needed and not included.
- **ড়, ঢ় and য় are stored as one character**, as Bengali keyboards type them. Unicode normalisation would split them, and searching would fail.
- **Tesseract gets one thread per page.** Several pages are read side by side instead. More threads for one page make it slower.
- **Tesseract cannot open files under a folder with Bengali letters**, such as `C:\Users\রহিম`. The short names that Windows keeps for such folders do not help, because Tesseract looks up the real name. For these accounts the temporary folder is in `C:\ProgramData`, closed to other users, and the models are linked into it (`app/core/workspace.py`).
- **The worker's children get an empty standard input.** If Tesseract inherited the pipe that the worker is listening on, Windows could block both.

## Updates

`app/updates/` checks the signature (Ed25519) of the list before reading it, then its expiry and number. `compat.py` picks versions that fit together. Packages are checked by SHA-256 and unpacked with strict rules for file names. `transaction.py` renames folders and writes each step to a journal first, so that a power cut at any moment can be undone. `helper.py` is the separate updater program. [UPDATE_RELEASE_GUIDE.md](../UPDATE_RELEASE_GUIDE.md) covers the publisher's side.

## The weekly update

`.github/workflows/update.yml` starts these jobs. No job can do more than its task needs, because one of them runs new software that nobody here has read.

| Job | Runs | Cannot |
|---|---|---|
| check | `scripts/auto_update.py find`: asks the official sources (`upstream.py`) and writes `plan.json` | Write to the repository |
| build | `scripts/auto_update.py build`: puts the new versions in, builds, tests, updates an older copy (`check_update.py`), installs and removes the program (`tests/clean_machine/check.ps1`) | See the signing key, write to the repository |
| install | The same `check.ps1` on two computers with different Windows versions that have never seen the build | See the signing key, write to the repository |
| publish | `publisher/auto_publish.py`: works out all versions and rules again from the plan, takes only the packages from "build", signs and publishes | Run anything that was downloaded |
| report | `scripts/auto_report.py`: opens or closes the issue for the owner | See the signing key |

Everything with a version is data: `requirements.lock`, `scripts/sources.json`, `scripts/part_versions.json` and `vendor-lock.json`. `apply()` in `auto_update.py` is the only code that changes them. The program that does the update has no lists of its own, so new libraries of OCRmyPDF, for example, end up in the right part by themselves.
