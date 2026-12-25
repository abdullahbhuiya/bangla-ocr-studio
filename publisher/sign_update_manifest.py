"""Sign updates.json with the publisher's private key.

    python publisher/sign_update_manifest.py release/updates.json --key C:\\Keys\\bangla-ocr-signing.pem

Asks for the passphrase, or reads it from BOS_SIGNING_PASSPHRASE.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from _common import load_private_key, stop

from app.updates.manifest import parse_manifest
from app.updates.signing import key_id, public_bytes, sign
from app.updates.trusted_keys import TRUSTED_KEYS


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--key", type=Path, required=True)
    arguments = parser.parse_args()
    raw = arguments.manifest.read_bytes()
    parse_manifest(raw)
    key = load_private_key(arguments.key)
    identity = key_id(public_bytes(key.public_key()))
    if identity not in TRUSTED_KEYS:
        stop(f"the program does not trust key {identity}; users would reject this manifest")
    target = arguments.manifest.with_name(arguments.manifest.name + ".sig")
    target.write_bytes(sign(raw, key))
    print(f"{target} written with key {identity}. Do not edit {arguments.manifest.name} any more.")


if __name__ == "__main__":
    main()
