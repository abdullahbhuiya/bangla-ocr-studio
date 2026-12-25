# Building the installer

## What you need

- 64-bit Windows 10 (1809 or later) or Windows 11, with about 3 GB of free space.
- An internet connection for the first build. Later builds work offline with `build_windows.bat -SkipDownload`.

Nothing has to be installed. The build brings its own Python and never uses the one on your computer or your PATH.

## One command

```
build_windows.bat
```

| Step | Result |
|---|---|
| `download_dependencies.ps1` | Downloads every file in `vendor-lock.json` from its official address and compares size and SHA-256 |
| Python and a virtual environment | `build\python`, `build\venv`, packages from `requirements.lock` with checksums |
| `scripts\build.py vendor stage` | Tesseract, models, fonts, OCRmyPDF and the PDF libraries, each in a folder of its own |
| `freeze` | PyInstaller makes the window, the OCR process and the updater |
| `assemble` | The program folder with licences and version registry in `dist\BanglaOCRStudio` |
| `audit` | Stops if any EXE or DLL needs a file that is neither included nor part of Windows 10 |
| Self-test | The packaged program reads its samples and checks all four formats |
| `pytest` | All automated tests, against the packaged program |
| `installer portable report` | `BanglaOCRStudio_Setup_x64.exe`, the portable ZIP and `build-report.md` in `dist\` |

Options: `-SkipDownload`, `-SkipTests`, `-Clean`. Everything that the tools print is in `build\build.log`.

## Test the installer on a clean computer

```
powershell -ExecutionPolicy Bypass -File tests\clean_machine\start_sandbox.ps1
```

This opens Windows Sandbox: a new Windows without network and without Python or Tesseract. There the script installs the program, runs its self-test, opens the window and uninstalls it again. The results are in `dist\clean_machine_results`. Add `-Documents D:\Scans` to have your own files processed as well. Windows Sandbox comes with the Pro, Enterprise and Education editions and must be turned on in "Turn Windows features on or off".

With another virtual machine, copy the installer and `tests\clean_machine\check.ps1` there, disconnect it from the network and run the script yourself.

## Before you give the installer to others

If you pass on a version of your own, enter your own GitHub repository in `app_config.json` and create your own signing keys. Otherwise your users would get the updates of this project. [UPDATE_RELEASE_GUIDE.md](../UPDATE_RELEASE_GUIDE.md) shows how.

An installer without a code-signing certificate makes Windows SmartScreen show a warning. Open-source projects can apply for free signing at [SignPath Foundation](https://signpath.org). Sign `BanglaOCRStudio.exe`, `BanglaOCRWorker.exe` and `BanglaOCRUpdater.exe` after `assemble`, and the installer at the end.

Inno Setup may be used for free. Its author asks companies and people who earn money with it to buy a licence.

## Working on the program

```
build\venv\Scripts\python.exe main.py          the window, from source
build\venv\Scripts\python.exe worker.py run scan.pdf
build\venv\Scripts\python.exe -m pytest tests
```

Programs started from source use the parts in `build\stage`. Set `BOS_APP_DIR` to use another folder, such as `dist\BanglaOCRStudio`.

## Changing a dependency

A build always uses the versions written in the project, never "the newest". Two things change them: the weekly update on GitHub, after its tests have passed, and you, on purpose. [UPDATE_RELEASE_GUIDE.md](../UPDATE_RELEASE_GUIDE.md) describes both.
