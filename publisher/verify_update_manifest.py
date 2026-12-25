"""Check a signed manifest exactly as the program will, before publishing it.

    python publisher/verify_update_manifest.py release/updates.json --files release --build dist/BanglaOCRStudio

``--files`` also checks the packages. ``--build`` also checks that a computer
with that build can install the updates. ``--online`` downloads every address.
"""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from _common import stop

from app.updates import compat, registry
from app.updates.archive import file_digest, unpack
from app.updates.errors import UpdateError
from app.updates.manifest import parse_manifest
from app.updates.signing import verify
from app.updates.trusted_keys import TRUSTED_KEYS


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--files", type=Path, help="folder with the packages")
    parser.add_argument("--build", type=Path, help="a program folder to test compatibility against")
    parser.add_argument("--channel", choices=("stable", "beta"), default="stable")
    parser.add_argument("--online", action="store_true", help="download and check every package")
    arguments = parser.parse_args()
    raw = arguments.manifest.read_bytes()
    try:
        signer = verify(raw, arguments.manifest.with_name(arguments.manifest.name + ".sig").read_bytes(), TRUSTED_KEYS)
        manifest = parse_manifest(raw)
        print(f"Signature: valid, key {signer}")
        print(f"Manifest:  number {manifest.number}, valid until {manifest.expires:%Y-%m-%d}")
        for release in manifest.releases:
            label = f"{release.component} {release.version} ({release.channel})"
            name = unquote(Path(urlsplit(release.url).path).name)
            if arguments.files and (arguments.files / name).exists():
                path = arguments.files / name
                if path.stat().st_size != release.size or file_digest(path) != release.sha256:
                    stop(f"{name} does not match the manifest")
                with tempfile.TemporaryDirectory() as folder:
                    unpack(path, Path(folder), release.component, release.unpacked_size)
                label += ": package matches and unpacks safely"
            if arguments.online:
                from app.updates.downloader import download

                with tempfile.TemporaryDirectory() as folder:
                    download(release.url, Path(folder) / name, release.size, release.sha256, lambda *_: None, lambda: None)
                label += ", download works"
            print(f"  {label}")
        if arguments.build:
            installed = registry.load(arguments.build / "component-registry.json")
            broken = compat.conflicts(installed, {})
            if broken:
                stop(f"the build itself is not consistent: {broken}")
            plan = compat.plan_all(manifest, installed, arguments.channel)
            names = ", ".join(f"{r.component} {r.version}" for r in plan.releases) or "nothing"
            print(f"Update All on {arguments.build.name} would install: {names}")
            for name in compat.candidates(manifest, installed, arguments.channel):
                if name not in {r.component for r in plan.releases}:
                    for conflict in compat.why_not(manifest, installed, arguments.channel, name):
                        print(f"  held back: {conflict.component} needs {conflict.needs} {conflict.rule}")
    except UpdateError as exc:
        stop(f"{exc.code}: {exc.detail or exc}")
    print("The manifest is ready to publish.")


if __name__ == "__main__":
    main()
