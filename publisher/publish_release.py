"""Upload a verified release folder to GitHub Releases.

    python publisher/publish_release.py release --repo OWNER/REPO --tag v1.0.1 --title "Bangla OCR Studio 1.0.1"

Uses the GitHub command line tool, signed in as the publisher. Files are
uploaded to a draft first, and it goes public only when all of them are there,
so users never see half a release.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

from _common import ROOT, stop


def patiently(command: list[str], attempts: int = 4) -> None:
    """Uploads of this size fail now and then."""
    for attempt in range(1, attempts + 1):
        if subprocess.run(command, check=False).returncode == 0:
            return
        if attempt < attempts:
            print(f"Attempt {attempt} failed, trying again.", flush=True)
            time.sleep(30 * attempt)
    raise subprocess.CalledProcessError(1, command)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--repo", required=True, help="OWNER/REPO; must be public")
    parser.add_argument("--tag", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--notes-file", type=Path)
    parser.add_argument("--extra", type=Path, action="append", default=[], help="other files, such as the installer")
    parser.add_argument("--target", help="commit that the release is made from; default: the newest on GitHub")
    parser.add_argument("--yes", action="store_true", help="do not ask before publishing")
    parser.add_argument("--dry-run", action="store_true", help="check everything, but publish nothing")
    arguments = parser.parse_args()
    gh = shutil.which("gh")
    if gh is None and not arguments.dry_run:
        stop("install the GitHub command line tool from https://cli.github.com and run 'gh auth login'")

    manifest = arguments.folder / "updates.json"
    check = [sys.executable, str(ROOT / "publisher" / "verify_update_manifest.py"), str(manifest)]
    if subprocess.run([*check, "--files", str(arguments.folder)], check=False).returncode:
        stop("the release was not published")
    packages = sorted(arguments.folder.glob("*.zip"))
    here = f"/{arguments.repo}/releases/download/{arguments.tag}/"
    if packages and here not in manifest.read_text(encoding="utf-8"):
        stop("no package address matches this repository and tag; check --base-url in generate_update_manifest.py")

    files = [manifest, manifest.with_name("updates.json.sig"), *packages, *arguments.extra]
    print("Files:", *(f"\n  {path.name}  {path.stat().st_size:,} bytes" for path in files))
    if arguments.dry_run:
        print(f"Dry run: {arguments.tag} was not published.")
        return
    if not arguments.yes and input(f"Publish to {arguments.repo} as {arguments.tag}? Type yes: ").strip() != "yes":
        stop("cancelled")
    notes = ["--notes-file", str(arguments.notes_file)] if arguments.notes_file else ["--notes", arguments.title]
    base = ["--repo", arguments.repo]
    target = ["--target", arguments.target] if arguments.target else []
    create = [gh, "release", "create", arguments.tag, *base, "--draft", "--title", arguments.title, *notes, *target]
    subprocess.run(create, check=True)
    try:
        patiently([gh, "release", "upload", arguments.tag, *base, *map(str, files), "--clobber"])
        patiently([gh, "release", "edit", arguments.tag, *base, "--draft=false", "--latest"])
    except subprocess.CalledProcessError:
        subprocess.run([gh, "release", "delete", arguments.tag, *base, "--yes"], check=False)  # half a draft
        stop("the upload failed; nothing was published")
    print(f"Published: https://github.com/{arguments.repo}/releases/tag/{arguments.tag}")


if __name__ == "__main__":
    main()
