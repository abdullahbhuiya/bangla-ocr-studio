"""Ed25519 signatures over the update manifest.

HTTPS shows that a file came from the server. Only this signature shows that
the publisher approved it, so nothing in a manifest is used before it passes.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from collections.abc import Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from app.updates.errors import SignatureInvalid

ALGORITHM = "ed25519"
_CONTEXT = b"Bangla OCR Studio update manifest v1\n"  # a signature for anything else never fits


def public_bytes(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def key_id(public_key: bytes) -> str:
    return hashlib.sha256(public_key).hexdigest()[:16]


def sign(manifest: bytes, private_key: Ed25519PrivateKey) -> bytes:
    """Create the contents of ``updates.json.sig``."""
    raw = public_bytes(private_key.public_key())
    entry = {
        "algorithm": ALGORITHM,
        "key_id": key_id(raw),
        "signature": base64.b64encode(private_key.sign(_CONTEXT + manifest)).decode("ascii"),
    }
    return (json.dumps({"schema_version": 1, "signatures": [entry]}, indent=2) + "\n").encode("ascii")


def verify(manifest: bytes, signature_file: bytes, trusted: Mapping[str, str]) -> str:
    """Return the id of the trusted key that signed, or raise ``SignatureInvalid``.

    ``trusted`` maps key ids to base64 public keys built into the program.
    """
    try:
        document = json.loads(signature_file)
        entries = document["signatures"]
        if document["schema_version"] != 1 or not isinstance(entries, list):
            raise ValueError("unsupported signature format")
    except (ValueError, KeyError, TypeError) as exc:
        raise SignatureInvalid(f"The signature file cannot be read: {exc}") from exc

    for entry in entries[:8]:
        if not isinstance(entry, dict) or entry.get("algorithm") != ALGORITHM:
            continue
        encoded = trusted.get(str(entry.get("key_id")))
        if encoded is None:
            continue
        try:
            key = Ed25519PublicKey.from_public_bytes(base64.b64decode(encoded, validate=True))
            key.verify(base64.b64decode(str(entry.get("signature")), validate=True), _CONTEXT + manifest)
        except (InvalidSignature, binascii.Error, ValueError):
            continue
        return str(entry["key_id"])
    raise SignatureInvalid("No signature from a trusted key matches this manifest.")
