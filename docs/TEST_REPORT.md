# Test report, version 1.0

Tests from 25 December 2026. `build-report.md` in every [release](https://github.com/abdullahbhuiya/bangla-ocr-studio/releases) lists the checksums of its files and what was tested for it.

## In short

- The program was built, installed, used, updated and uninstalled on **real Windows**: Windows Server 2025, which has the same core as Windows 11 24H2, and Windows Server 2022. GitHub sets these computers up anew for every run. Every check passed. The build, the automated tests, an update and the installation are repeated before every release.
- **Windows 10 and 11 themselves have not been tested yet.** GitHub offers only the server editions. Sections 16 (clean Windows 10 computer) and 20.12 (updater on Windows 10) of the specification stay open until somebody does that. `tests/clean_machine/` runs this test by itself in Windows Sandbox.

## Real Windows

| Check | Windows Server | Result |
|---|---|---|
| `build_windows.ps1` on a computer without anything prepared for it | 2025 | Program, installer, portable ZIP and report in 16 minutes, 12 of them for the tests |
| Automated tests on the packaged program | 2025 | 225 passed. Four more need git and ran on Linux |
| Self-test: two scans and a mixed PDF, four formats each | both | 40 of 40 checks passed, while the firewall kept the program offline |
| Installation without administrator rights, shortcuts, entry in the list of installed apps | both | Present and correct |
| Window with two documents, START OCR | both | All four formats written, two seconds per page |
| Uninstalling | both | Program, shortcuts and entry are gone |
| All eight parts replaced by the installed updater | 2025 | Installed, self-test passed again |
| "Check for Updates" and "Update All" pressed in the installed program, with the list and the packages on GitHub | both | OCRmyPDF and the font replaced 16 seconds after the click, the program stayed open |
| The same buttons: program 1.0.0 to 1.0.1, then "Restore Previous Version", then 1.0.1 again | both | Each step took 7 to 11 seconds, download included. The program closed, opened again and said what had happened. OCR worked afterwards |
| Scan with 300 pages | 2025 | Ten minutes on four processors, two seconds per page, at most 581 MB of memory. Text on all 300 pages |
| Windows Defender with the definitions of that day | 2025 | Nothing found in the installer and the program folder. Its own test file was found |

For the check with two parts, the version numbers in the installed program were lowered first, because nothing newer was published yet.

## Where the other tests ran

| System | What ran there |
|---|---|
| Linux, Python 3.12 | Automated tests on the source code |
| Wine 9.0 as Windows 10, Python 3.12.16 for Windows | Automated tests on the packaged program and the official Tesseract 5.5.6 for Windows |
| Two more Wine systems, new and empty, without a network interface | Installer, window, batch, self-test, portable version, uninstaller |
| The same, with a local HTTPS server | Updates, a faulty update, return to the previous version |

Wine runs Windows programs on Linux. It finds missing files, wrong paths and crashes, but it is not Windows. Stand-ins were added there for `CopyFile2`, the colour profile library `mscms.dll` and the ICU library. None of them is in the installer.

## Installer and window, in Wine

| Check | Result |
|---|---|
| Installation without administrator rights and without network | Finished in 15 seconds |
| Python, Tesseract and OCRmyPDF on the system | None found |
| Batch of six files with Bengali names, one of them damaged | 5 files done in all formats. The damaged one is marked with the reason |
| Text in PDF, TXT and Word compared, for all five files | Identical |
| Search for the longest Bengali word in the new PDFs | Found in every PDF whose text was read by OCR |
| Cancel in the middle of a batch | Finished file kept, nothing half-finished left, the rest still in the queue |
| Installation into `C:\আমার প্রোগ্রাম\বাংলা ওসিআর` | 40 of 40 checks passed |
| Portable version in a folder with a Bengali name | 40 of 40 checks passed. Settings stay in its own folder |
| Installation over an older copy, wizard in Bengali | Works. The program starts in Bengali |
| Uninstalling while the program is open | Asks to close it first |
| Uninstalling, also after several updates | Program, shortcuts and entry are gone. Asks about the settings. Documents stay |

## Recognition

Wrong characters per 100, comparing the text file of the packaged Windows program with the correct text. Runs of spaces and line breaks count as one space.

| Page | Official model alone | This program |
|---|---:|---:|
| Government book of historical documents, scanned at 110 dpi | 3.02 | 0.40 |
| Book printed in 1936 | 6.03 | 5.02 |
| Book printed in 1965, Linotype | 19.17 | 8.35 |
| Book printed in 1930 | 8.74 | 5.11 |
| Book printed in 1941, with English passages | 10.63 | 6.21 |
| Font Mina, clean / soft / poor print | 8.36 / 9.10 / 8.27 | 1.49 / 1.39 / 1.11 |
| Font Tiro Bangla, clean / soft / poor print | 4.09 / 4.41 / 4.13 | 0.19 / 0.28 / 0.28 |

In 18 of the 19 documents measured here, the text in the PDF equals the text file, to within one character. The government page has a numbered list; there the PDF holds the numbers in a different place.

The first five are public scans from Bengali Wikisource, compared with the proofread text there. They are not part of this package. The last two of them were added when the recognition rules were nearly finished. Only two small rules were still added after looking at them, which changed their results by 0.3 at most. So they show best what to expect from another old book. The font pages contain ঐ, ঔ, ঋ and ঊ far more often than ordinary text does.

Most mistakes that remain in old books are old spellings written the modern way (কর্ম্মচারী as কর্মচারী) and worn letters. A page takes about 10 seconds on one processor core. Computers with more cores read several pages at once.

The samples in `tests/data` are modern print made for these tests:

| Sample | Official model alone | This program |
|---|---:|---:|
| Scan, two pages with English lines | 0.41 | 0.00 |
| Photo of a page with a shadow | 1.04 | 0.00 |
| Low resolution | 0.00 | 0.00 |
| Tilted page | 0.27 | 0.00 |
| Sideways page | 0.81 | 0.00 |
| TIFF with two pages | 0.00 | 0.00 |
| English page | 0.00 | 0.00 |
| Page full of ঐ, ঔ, ঋ and ঊ | 3.81 | 0.00 |

## Specification, section 14

| Requirement | Where |
|---|---|
| Dependency discovery, Tesseract invocation | `test_ocr.py`: parts are found in the program folder, PATH is never used, Bengali folder and account names |
| Bengali, English and mixed text | `test_ocr.py`: scans, photo with shadow, low resolution, tilted, sideways, with stamp, TIFF with two pages |
| Tagged PDF, existing text, Smart and Force OCR | `test_ocr.py`: good digital pages stay as they are. Bijoy fonts and faulty text layers are read again |
| TXT, Markdown, DOCX | `test_ocr.py`, `test_text.py`: all formats contain the same text in the right order |
| Batch and cancelling | `test_ocr.py`, `test_gui.py` |
| Unicode: conjuncts, reph, ya-phala, vowel signs, Bengali digits | `test_text.py`, `test_reading.py`, correct texts in `tests/data` |
| Scaling 100, 125, 150 and 200 % | `test_gui.py`: START OCR stays visible and complete |

## Specification, section 20.12

`test_updates.py` uses a local HTTPS server and real signed packages. It covers every case on the list: no update; updates of the program, Tesseract, Bengali model, English model and OCRmyPDF; several at once; Update All; single parts; interrupted download; wrong checksum; wrong signature; versions that do not fit together; no internet; failed installation; rollback; restart; update found during OCR; settings and results kept. It also covers expired and older lists, redirects without HTTPS and packages with dangerous file names.

The packaged program was also updated by hand in Wine, with packages made by the publisher tools:

| Check | Result |
|---|---|
| Update All: program 1.0.0 to 1.0.1, OCRmyPDF 17.15.1 to 17.16.0 | Installed and checked 18 seconds after the download. The program restarted and named both parts. Settings kept |
| Update All with a deliberately broken version 1.0.2 | The check after installing failed. 1.0.0 and 17.15.1 were back after 16 seconds, the program restarted and explained what had happened. The self-test then passed again |
| Restore Previous Version | Back to 1.0.0 and 17.15.1 |

## Found and fixed during the tests

- Tesseract could not open its models if a folder or the Windows account had a Bengali name.
- The OCR process could hang at the second document, because Tesseract inherited its connection to the window.
- The official Bengali model cannot write ঐ, ঔ, ঋ and ঊ. A second model was trained for them, see `training/README.md`.
- Numbers of a list were read as a column of their own.
- Buttons in the update window were cut off, and its message did not change while an update was downloaded.

## The weekly update

| Check | Result |
|---|---|
| Real new versions of OCRmyPDF (17.16.0) and pypdfium2 (5.16.0) put in by `auto_update.py`, built in Wine | All tests passed. A copy of 1.0.0 was updated to them |
| First release, by GitHub alone | Built, tested, signed and published. All files were then downloaded again and checked |
| Second release (1.0.1), by GitHub alone | Only the changed part was packed. The published 1.0.0 was updated to it first, as a test |
| Looking for new versions while pretending to have old ones | Tesseract, the font, Python and the page direction model were found at their official addresses, and the files are the ones already in use |
| A server that did not answer | Nothing was published and the owner was told. Since then, downloads are more patient and everything is tried twice |

## Not tested

- Windows 10 and Windows 11 themselves, with the SmartScreen warning, other antivirus programs, and real screens at 125 to 200 %.
- `tests/clean_machine/start_sandbox.ps1`. The test inside it, `check.ps1`, ran on GitHub.
