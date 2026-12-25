"""Shared by the publisher tools. Run them from the project folder."""

from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASSPHRASE_VARIABLE = "BOS_SIGNING_PASSPHRASE"


def stop(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(1)


def load_private_key(path: Path):  # type: ignore[no-untyped-def]
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    data = path.read_bytes()
    try:
        key = serialization.load_pem_private_key(data, password=None)
    except TypeError:  # the file is protected
        phrase = os.environ.get(PASSPHRASE_VARIABLE) or getpass.getpass(f"Passphrase for {path.name}: ")
        try:
            key = serialization.load_pem_private_key(data, password=phrase.encode("utf-8"))
        except ValueError:
            stop("the passphrase is wrong")
    if not isinstance(key, Ed25519PrivateKey):
        stop(f"{path} is not an Ed25519 key")
    return key
