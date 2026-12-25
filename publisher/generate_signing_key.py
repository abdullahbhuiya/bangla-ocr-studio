"""Create the key pair that signs updates. Do this once.

    python publisher/generate_signing_key.py C:\\Keys\\bangla-ocr-signing.pem --install

The private key is written to the file you name, protected by a passphrase.
``--install`` adds the public key to the program's source.

``--for-github`` makes the second key, for the weekly automatic update. It has no
passphrase, because GitHub keeps it as an encrypted secret. Delete the file
after you have copied its text into the secret.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import os
import re
from pathlib import Path

from _common import PASSPHRASE_VARIABLE, ROOT, stop
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.updates.signing import key_id, public_bytes

KEYS_FILE = ROOT / "app" / "updates" / "trusted_keys.py"


def install(identity: str, public: str) -> None:
    text = KEYS_FILE.read_text(encoding="utf-8")
    match = re.search(r"TRUSTED_KEYS: dict\[str, str\] = \{(.*?)\}\s*$", text, re.DOTALL)
    if not match:
        stop(f"{KEYS_FILE} has an unexpected layout")
    entries = dict(re.findall(r'"([0-9a-f]{16})": "([A-Za-z0-9+/=]+)"', match.group(1)))
    entries[identity] = public
    body = "".join(f'    "{name}": "{value}",\n' for name, value in entries.items())
    text = text[: match.start()] + "TRUSTED_KEYS: dict[str, str] = {\n" + body + "}\n"
    KEYS_FILE.write_text(text, encoding="utf-8", newline="\n")


def ask_passphrase() -> str:
    phrase = os.environ.get(PASSPHRASE_VARIABLE)
    if not phrase:
        phrase = getpass.getpass("Choose a passphrase (12 characters or more): ")
        if phrase != getpass.getpass("Type it again: "):
            stop("the passphrases differ")
    if len(phrase) < 12:
        stop("the passphrase is too short")
    return phrase


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path, help="where to keep the private key; not inside the project")
    parser.add_argument("--install", action="store_true", help="trust the new public key in the program")
    parser.add_argument("--for-github", action="store_true", help="no passphrase; for the secret UPDATE_SIGNING_KEY")
    arguments = parser.parse_args()

    target = arguments.file.resolve()
    if target.exists():
        stop(f"{target} already exists")
    if ROOT in target.parents:
        stop("keep the private key outside the project folder, so it is never published")
    protection: serialization.KeySerializationEncryption = serialization.NoEncryption()
    if not arguments.for_github:
        protection = serialization.BestAvailableEncryption(ask_passphrase().encode("utf-8"))

    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, protection)
    target.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
        stream.write(pem)
    raw = public_bytes(key.public_key())
    identity, public = key_id(raw), base64.b64encode(raw).decode("ascii")
    print(f"Private key: {target}\nKey id:      {identity}\nPublic key:  {public}")
    if arguments.install:
        install(identity, public)
        print(f"Added to {KEYS_FILE.relative_to(ROOT)}. Build a new version to ship it.")
    if arguments.for_github:
        print("Copy the whole text of the file into the secret UPDATE_SIGNING_KEY on GitHub, then delete the file.")
    else:
        print("Make two backups of the private key. Without it you cannot publish updates.")


if __name__ == "__main__":
    main()
