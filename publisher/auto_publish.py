"""Sign and publish what the build job made. Runs on GitHub, in the only job that knows the signing key.

    python publisher/auto_publish.py --plan plan --release release --repo OWNER/REPO

The build job runs new versions of other people's software, so nothing that it
says is believed. Versions, rules, addresses and notes are worked out again from
the plan and from this repository. Only the packages themselves are taken over.

The key is the text of a PEM file in the environment variable
UPDATE_SIGNING_KEY. It is never written to a file.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from _common import ROOT, stop
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from generate_update_manifest import build_manifest
from package_component import describe, package_name
from packaging.version import Version

from app.updates.archive import unpack
from app.updates.manifest import MAX_UNPACKED, parse_manifest
from app.updates.signing import key_id, public_bytes, sign, verify
from app.updates.trusted_keys import TRUSTED_KEYS
from scripts import auto_update

KEY_VARIABLE = "UPDATE_SIGNING_KEY"
EXTRAS = ("BanglaOCRStudio_Setup_x64.exe", "BanglaOCRStudio_Portable_x64.zip", "build-report.md")


def signing_key() -> Ed25519PrivateKey:
    text = os.environ.pop(KEY_VARIABLE, "").strip()  # programs that are started later do not see it
    if not text:
        stop(f"the repository has no secret named {KEY_VARIABLE}; UPDATE_RELEASE_GUIDE.md explains how to add it")
    try:
        key = serialization.load_pem_private_key((text + "\n").encode(), password=None)
    except (ValueError, TypeError):
        stop(f"the secret {KEY_VARIABLE} is not complete. Copy the whole file, with its first and last line")
    if not isinstance(key, Ed25519PrivateKey) or key_id(public_bytes(key.public_key())) not in TRUSTED_KEYS:
        stop(f"the program does not trust the key in {KEY_VARIABLE}")
    return key


def git(*arguments: str) -> str:
    result = subprocess.run(["git", *arguments], cwd=ROOT, check=False, capture_output=True, text=True)
    if result.returncode:
        stop(f"git {arguments[0]}: {result.stderr.strip()}")
    return result.stdout.strip()


def collect(plan: dict, accepted: list[str], incoming: Path, outgoing: Path) -> list[str]:
    """Copy the packages that have a new version, and describe them from our own data."""
    from scripts.build import registry_entries

    entries, released = registry_entries(), plan["published"]
    entries["app"]["version"] = auto_update.app_version()
    new = [n for n, entry in entries.items() if n not in released or Version(entry["version"]) > Version(released[n])]
    for name in new:
        archive = incoming / f"{package_name(name, entries[name]['version'])}.zip"
        if not archive.is_file() or archive.is_symlink():
            stop(f"the build did not deliver {archive.name}")
        shutil.copyfile(archive, outgoing / archive.name)
        with tempfile.TemporaryDirectory() as folder:
            unpack(outgoing / archive.name, Path(folder), name, MAX_UNPACKED)
            size = sum(path.stat().st_size for path in Path(folder).rglob("*") if path.is_file())
        details = describe(name, entries[name], outgoing / archive.name, size, auto_update.notes_for(plan, accepted, name))
        auto_update.save(outgoing / f"{archive.stem}.json", details)
    return new


def release_notes(plan: dict, accepted: list[str]) -> str:
    lines = [f"- **{auto_update.SHOWN[n]}**: {auto_update.summary(plan['groups'][n]['changes'], 40)}" for n in accepted]
    if lines:
        lines = ["New versions, tested and packed automatically:", "", *lines, ""]
    elif auto_update.app_version() != plan["published"].get("app"):
        for text in reversed(auto_update.changelog(auto_update.app_version()).values()):  # Bengali first
            lines += [text, ""]
    return "\n".join([
        *lines,
        "**প্রথমবার ইনস্টল করতে** `BanglaOCRStudio_Setup_x64.exe` নামিয়ে চালান। আগে থেকে ইনস্টল করা থাকলে "
        "প্রোগ্রামের **আপডেট দেখুন** বোতাম চাপুন, এখান থেকে কিছু নামাতে হবে না।", "",
        "**First installation:** download and run `BanglaOCRStudio_Setup_x64.exe`. If the program is already installed, press "
        "**Check for Updates** in it instead.", "",
        "The other files are for the update function of the program.",
    ])  # fmt: skip


def confirm(raw: bytes, repository: str) -> None:
    """Get everything from the address that the program uses, and check it as the program does."""
    address = f"https://github.com/{repository}/releases/latest/download/updates.json"
    for _ in range(20):
        online = auto_update.published(address)
        if online and online[0] == raw:
            break
        time.sleep(15)
    else:
        stop(f"the new list is not at {address}")
    with tempfile.TemporaryDirectory() as name:
        path = Path(name) / "updates.json"
        path.write_bytes(online[0])
        path.with_name("updates.json.sig").write_bytes(online[1])
        check = [sys.executable, str(ROOT / "publisher" / "verify_update_manifest.py"), str(path), "--online"]
        if subprocess.run(check, check=False).returncode:
            stop("users cannot download everything that was published")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--release", type=Path, required=True, help="what the build job delivered")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--dry-run", action="store_true", help="do everything except pushing and publishing")
    arguments = parser.parse_args()
    key = signing_key()
    plan = auto_update.load(arguments.plan / "plan.json")
    result = auto_update.load(arguments.release / "result.json")
    accepted = [name for name in plan["groups"] if name in result["accepted"]]
    auto_update.apply(plan, accepted)

    previous = None
    if (arguments.plan / "updates.json").exists():
        raw = (arguments.plan / "updates.json").read_bytes()
        verify(raw, (arguments.plan / "updates.json.sig").read_bytes(), TRUSTED_KEYS)
        previous = json.loads(raw)
    version, released = auto_update.app_version(), plan["published"].get("app")
    moment = datetime.now(UTC)
    tag = f"v{version}" if version != released else f"v{version}-parts-{moment:%Y%m%d-%H%M}"
    title = f"Bangla OCR Studio {version}" + ("" if version != released else f", parts of {moment:%Y-%m-%d}")

    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        new = collect(plan, accepted, arguments.release, folder)
        address = f"https://github.com/{arguments.repo}/releases/download/{tag}/"
        manifest = build_manifest(folder, address, previous, 365)
        raw = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
        parse_manifest(raw)
        (folder / "updates.json").write_bytes(raw)
        (folder / "updates.json.sig").write_bytes(sign(raw, key))
        del key
        (folder / "notes.md").write_text(release_notes(plan, accepted), encoding="utf-8")
        print(f"{tag}: {', '.join(new) or 'no new parts'}; list number {manifest['manifest_version']}")

        if git("status", "--porcelain", "--untracked-files=no"):
            message = "; ".join(f"{auto_update.SHOWN[n]}: {auto_update.summary(plan['groups'][n]['changes'], 3)}" for n in accepted)
            git("commit", "--all", "--message", f"Automatic update\n\n{message}")
            if not arguments.dry_run:  # refused if somebody changed the repository during the build
                git("push", "origin", "HEAD:main")
        command = [
            sys.executable, str(ROOT / "publisher" / "publish_release.py"), str(folder), "--repo", arguments.repo, "--tag", tag,
            "--title", title, "--notes-file", str(folder / "notes.md"), "--target", git("rev-parse", "HEAD"), "--yes",
        ]  # fmt: skip
        for extra in EXTRAS:
            if not (arguments.release / extra).is_file():
                stop(f"the build did not deliver {extra}")
            command += ["--extra", str(arguments.release / extra)]
        if arguments.dry_run:
            command.append("--dry-run")
        if subprocess.run(command, check=False).returncode:
            stop("nothing was published")
        if not arguments.dry_run:
            confirm(raw, arguments.repo)


if __name__ == "__main__":
    main()
