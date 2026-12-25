# Publishing updates

This guide is for the publisher of Bangla OCR Studio. It explains how new versions of the program, of Tesseract, of a language model or of a library reach the people who already use it.

`OWNER/REPO` stands for the public GitHub repository everywhere below.

## How it works

1. Every copy of the program knows one address: `update_manifest_url` in `app_config.json`.
2. At that address is `updates.json`, a list of packages with their versions, sizes, SHA-256 checksums and compatibility rules. Beside it is `updates.json.sig`, its signature.
3. The program accepts the list only if it was signed with a key that it trusts, has not expired, and its number is not lower than the last one it saw.
4. It then downloads the packages over HTTPS, checks each checksum, installs them, tests the result, and puts the old version back if anything fails.

The program never downloads anything from Tesseract, OCRmyPDF or the other projects themselves. They do not know this program, and nobody has tested their newest version with it. The weekly update below does that first.

## The weekly update

`.github/workflows/update.yml` runs on GitHub every Saturday at about 9:30 in Dhaka. It costs nothing for a public repository. Your own computer does not have to be on.

| Step | What happens |
|---|---|
| Check | Asks the official sources for new versions of Tesseract, the language models, the font, Python, OCRmyPDF, the PDF libraries and everything they need |
| Build | Puts the new versions into the program and builds it on a real Windows computer. Runs all automated tests, updates a copy of the published version, and installs, uses and removes the program. If something fails, the new versions are tried one group at a time, and only the ones that pass are kept |
| Install | Installs, uses and removes the finished program on two more Windows computers |
| Publish | Signs the list and publishes the packages and a new installer. Saves the new version numbers in the repository. Then downloads everything again, as the program would |
| Report | Opens an issue in Bengali if you are needed, and closes it when all is well again |

If nothing is new, it stops after the first step. If a step fails, nothing is published and users keep what they have. Everything is then tried once more after ten minutes, because servers are sometimes busy, and you hear of it only if that fails too. The week after, it starts afresh.

### What it does not take

The rules are in `automation.toml`:

- A new version must have been public for 7 days (`wait_days`). Broken or malicious versions are usually found and withdrawn within that time.
- Small libraries alone are published at most every 28 days (`quiet_days`), so that users are not asked every week.
- Versions with big changes, such as Tesseract 6, need a person (`[below]`). An issue tells you when one appears. To accept it, raise the limit there and the rule for that part in `registry_entries()` in `scripts/build.py`, then start the update by hand.
- `hold = ["tesseract"]` keeps a part at its present version.
- A library with an unknown or unsuitable licence stops the build (`scripts/licenses.py`).

### Start it by hand

On GitHub: **Actions → Weekly update → Run workflow**. Tick the box to make a release even if nothing is new.

Choose another branch than `main` to try something out: everything is built and tested, but nothing is published.

### Switch it off

On GitHub: **Actions → Weekly update → ··· → Disable workflow**. Users can still be given updates by hand, see below.

## Look after the keys

Two keys can sign updates. The program trusts both.

| | Master key | GitHub key |
|---|---|---|
| File | `BanglaOCRStudio-signing-key.pem`, encrypted with a passphrase | `github-automation-key.pem`, not encrypted |
| Where it belongs | With you, offline | Only in the repository secret `UPDATE_SIGNING_KEY`. Delete the file afterwards |
| Used for | Emergencies and updates made by hand | The weekly update |

**Whoever can change this repository can publish software to your users.** That is the price of an update that needs nobody. So:

- Turn on two-factor authentication for your GitHub account.
- Give write access only to people you trust, and remove it when it is no longer needed.
- Keep two backups of the master key and of its passphrase, in separate places: the file on a USB stick or an encrypted drive, the passphrase in a password manager or on paper.
- Never put a key in the project folder, in an email or in a chat. The tools refuse to create one inside the project folder, and `.gitignore` excludes `*.pem`.

GitHub shows a secret to nobody, not even to you. Of all the steps, only "Publish" gets it, and that job runs nothing but the scripts of this repository.

### If somebody got the GitHub key or access to the repository

1. Remove the stranger's access. Delete the secret `UPDATE_SIGNING_KEY` and switch the weekly update off.
2. Make a new GitHub key: `python publisher/generate_signing_key.py D:\Keys\new-github-key.pem --for-github --install`.
3. Delete the old GitHub key from `app/updates/trusted_keys.py`. Keep the master key there.
4. Check the repository for changes that are not yours. Raise `APP_VERSION`, and publish this version by hand, signed with the **master key**. Programs that install it no longer trust the stolen key.
5. Store the new key as the secret and switch the weekly update on again.

### If the master key is lost or stolen

Lost: make a new one with `generate_signing_key.py ... --install` and raise `APP_VERSION`. The weekly update signs it with the GitHub key, and all users get it. If both keys are lost, users must download a new installer by hand.

Stolen: do the same, and delete the old master key from `trusted_keys.py`.

## One-time preparation

1. Create a **public** GitHub repository and upload the source code. The licence (AGPL) requires that users can get the source.
2. Enter your addresses in `app_config.json`:

   ```json
   {
     "update_manifest_url": "https://github.com/OWNER/REPO/releases/latest/download/updates.json",
     "source_code_url": "https://github.com/OWNER/REPO",
     "website_url": ""
   }
   ```

   Do this before you build the installer that you give to people. Copies without an address can only use an address typed into Tools & Settings → Updates.
3. Make a key for GitHub: `python publisher/generate_signing_key.py D:\Keys\github-automation-key.pem --for-github --install`.
4. On GitHub: **Settings → Secrets and variables → Actions → New repository secret**. Name: `UPDATE_SIGNING_KEY`. Secret: the whole text of the key file, with its first and last line. Then delete the file.
5. Start the weekly update by hand once. It publishes the first release.

## Publish a new version of the program

1. Change the program. Raise `APP_VERSION` in `app/version.py`, for example to `1.1.0`, and add a section `## 1.1.0 (date)` with the changes to `CHANGELOG.md`. Users see this section in the update window. What follows a line `বাংলায়:` is shown to those who use the program in Bengali.
2. Build and test on your computer if you can: `build_windows.bat`.
3. Push to `main`. A changed `app/version.py` starts the weekly update at once, and it builds, tests, signs and publishes the new version.

## Publish by hand

Without the weekly update, the same tools work on your own Windows computer. Install the [GitHub command line tool](https://cli.github.com) and run `gh auth login`. Then build, which stops if a test fails:

```
build_windows.bat
set PY=build\venv\Scripts\python.exe
```

1. Pack what changed. The ids of the parts are `app`, `tesseract`, `model-ben`, `model-eng`, `model-osd`, `ocr-pipeline` (OCRmyPDF and its libraries), `pdf-engine` (PyMuPDF and pypdfium2) and `fonts`. `--component` can be repeated.

   ```
   %PY% publisher\package_component.py --build dist\BanglaOCRStudio --component app --output release ^
       --notes-en "Fixes page order in long documents." --notes-bn "বড় নথিতে পৃষ্ঠার ক্রম ঠিক করা হয়েছে।"
   ```

2. Create the list. Give the list that is online now as `--previous`, so that its number goes up and older packages stay available:

   ```
   curl -L -o previous.json https://github.com/OWNER/REPO/releases/latest/download/updates.json
   %PY% publisher\generate_update_manifest.py release --previous previous.json ^
       --base-url https://github.com/OWNER/REPO/releases/download/v1.0.1/
   ```

   For the very first release, leave out `--previous`.
3. Sign it. You are asked for the passphrase:

   ```
   %PY% publisher\sign_update_manifest.py release\updates.json --key D:\Keys\BanglaOCRStudio-signing-key.pem
   ```

4. Check it exactly as the program will. `--build` must point to a copy of the version that users have **now**:

   ```
   %PY% publisher\verify_update_manifest.py release\updates.json --files release --build C:\Old\BanglaOCRStudio
   ```

5. Publish. Files go to a draft first and become visible only when all are uploaded:

   ```
   %PY% publisher\publish_release.py release --repo OWNER/REPO --tag v1.0.1 --title "Bangla OCR Studio 1.0.1" ^
       --extra dist\BanglaOCRStudio_Setup_x64.exe --extra dist\BanglaOCRStudio_Portable_x64.zip
   ```

   The weekly update tests the next version against `BanglaOCRStudio_Portable_x64.zip`, so do not leave it out.
6. Check the published files with `verify_update_manifest.py release\updates.json --online`, then press **Check for Updates** in an older copy of the program.

### Change a part by hand

1. Change the version on purpose:
   - Python libraries: edit `requirements.txt`, then make a new lock file with
     `uv pip compile requirements.txt requirements-dev.txt --python-platform x86_64-pc-windows-msvc --python-version 3.12 --generate-hashes --no-header --output-file requirements.lock`.
   - Tesseract, models, fonts and Python: edit `scripts/sources.json`. Use only the official addresses.
   - Download the new files to `vendor/downloads`, compare their checksums with what the project publishes, and run `python scripts/make_vendor_lock.py --downloads vendor/downloads`.
   - Raise the number of `ocr-pipeline` or `pdf-engine` in `scripts/part_versions.json` if one of their libraries changed.
2. Read the licence of the new version. Update `scripts/licenses.py` if a library was added or changed its licence.
3. Build and test with `build_windows.bat`.
4. Push to `main` and start the weekly update by hand, or follow the steps above.

The compatibility rules are in `registry_entries()` in `scripts/build.py`. If a new part needs a newer program, raise its `app` rule there. Users then get both together or neither.

## Rules that keep users safe

- Never change a package after it is published. Raise the version instead. The tools refuse the same version with other contents.
- The list expires after a year (`--valid-days`). The weekly update renews it in time. Without it, publish a new list before that, even without new packages, or users see an error when they check for updates. OCR itself never stops working.
- Offer risky changes first with `--channel beta`. Only users who chose the beta channel get them.
- To withdraw a faulty version, publish a higher version that works. Programs never go back to a lower version by themselves. Users can press **Restore Previous Version**.

## What the program refuses

| Situation | What happens |
|---|---|
| List or package changed, or signed with an unknown key | Rejected, nothing is installed |
| List expired, or older than one seen before | Rejected |
| Address without HTTPS, or a redirect to one | Rejected |
| Package with paths outside its own folder | Rejected |
| Versions that do not fit together | Not offered, with the reason |
| Download interrupted | Continues where it stopped |
| Test after installing fails, or the power goes out | The previous version is put back |
