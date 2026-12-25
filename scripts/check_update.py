"""Install new packages over an older copy of the program, with the older copy's own updater.

    python scripts/check_update.py --packages release --program dist/BanglaOCRStudio [--older older/BanglaOCRStudio]

This is what will happen on the computers of the users. The packages come from
a small HTTPS server on this computer and are signed with a key that is thrown
away afterwards. Without --older, a copy of the new program plays the older one.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging.version import Version

from app.paths import UPDATER_EXE, WORKER_EXE, Layout
from app.updates import registry, signing
from app.updates.service import UpdateService
from app.updates.transaction import Transaction
from tests.update_lab import Server, make_certificate, publisher_tool


def versions(program: Path) -> dict[str, Version]:
    data = json.loads((program / "component-registry.json").read_text(encoding="utf-8"))
    return {name: Version(entry["version"]) for name, entry in data["components"].items()}


def text(parts: dict[str, Version]) -> str:
    return ", ".join(f"{name} {version}" for name, version in sorted(parts.items()))


def play_older(program: Path, packages: set[str]) -> None:
    """Give the parts that will be replaced a lower version number."""
    path = program / "component-registry.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for name in packages:
        data["components"][name]["version"] = "0.1"
    path.write_text(json.dumps(data), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--packages", type=Path, required=True, help="folder made by package_component.py")
    parser.add_argument("--program", type=Path, required=True, help="the new program folder")
    parser.add_argument("--older", type=Path, help="program folder of the published version")
    arguments = parser.parse_args()
    offered = {}
    for path in arguments.packages.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        if "component" in data:
            offered[data["component"]] = Version(data["version"])
    if not offered:
        print("No part has a new version, so there is nothing to update.")
        return

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name)
        installed, published = folder / "BanglaOCRStudio", folder / "published"
        shutil.copytree(arguments.older or arguments.program, installed)
        if not arguments.older:
            play_older(installed, set(offered))
        before = versions(installed)

        published.mkdir()
        for path in arguments.packages.glob("*.zip"):
            shutil.copy2(path, published)
            shutil.copy2(path.with_suffix(".json"), published)
        certificate, key_file = make_certificate(folder)
        os.environ["SSL_CERT_FILE"] = str(certificate)
        server = Server(published, certificate, key_file)
        manifest = publisher_tool("generate_update_manifest").build_manifest(published, server.url, None, 30)
        raw = json.dumps(manifest).encode()
        key = Ed25519PrivateKey.generate()
        public = signing.public_bytes(key.public_key())
        (published / "updates.json").write_bytes(raw)
        (published / "updates.json.sig").write_bytes(signing.sign(raw, key))

        layout = Layout(installed, folder / "config", folder / "data")
        trusted = {signing.key_id(public): base64.b64encode(public).decode()}
        service = UpdateService(layout, server.url + "updates.json", trusted_keys=trusted)
        plan = service.check().plan
        planned = {release.component: release.version for release in plan.releases}
        if planned != offered:
            raise SystemExit(f"Update All would install: {text(planned)}\nbut these are new: {text(offered)}")
        transaction = service.prepare(plan)
        server.stop()

        # The installed updater runs from a copy, because it is replaced too.
        transaction._save(restart=[], wait_pid=0, language="en")
        runner = folder / "runner"
        shutil.copytree(installed / "updater", runner)
        command = [str(runner / UPDATER_EXE), "--transaction", str(transaction.journal)]
        code = subprocess.run(command, cwd=runner, timeout=900, check=False).returncode
        log = folder / "data" / "logs" / "updater.log"
        print(log.read_text(encoding="utf-8") if log.exists() else "the updater wrote no log")
        after = versions(installed)
        if code or Transaction(transaction.journal).unfinished or any(after[part] != version for part, version in offered.items()):
            raise SystemExit(f"The update failed with code {code}\nbefore: {text(before)}\nafter: {text(after)}")
        registry.load(installed / "component-registry.json")
        report = folder / "report"
        check = subprocess.run([str(installed / WORKER_EXE), "self-test", "--report", str(report)], timeout=900, check=False)
        if check.returncode:
            raise SystemExit("The updated program does not pass its self-test")
    print("Updated and tested:", ", ".join(f"{part} {before.get(part, '-')} to {version}" for part, version in offered.items()))


if __name__ == "__main__":
    main()
