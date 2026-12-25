"""Age identity custody and record encryption for the Secrets Store (ADR 0241).

The active private key lives in one 0600 key file outside the Secrets Store database, so a copy of
the database alone decrypts nothing. Every record is age ciphertext to the active recipient.
"""

from __future__ import annotations

import os
from pathlib import Path
import tempfile

import pyrage
from pyrage import x25519

KEY_FILE_MODE = 0o600


class KeyFileError(RuntimeError):
    """The key file exists but does not hold a usable age identity."""


def generate_identity() -> x25519.Identity:
    return x25519.Identity.generate()


def recipient_of(identity: x25519.Identity) -> str:
    return str(identity.to_public())


def identity_from_text(text: str) -> x25519.Identity:
    """Parse an `AGE-SECRET-KEY-` line as the operator copied it."""
    try:
        return x25519.Identity.from_str(text.strip())
    except (ValueError, pyrage.IdentityError) as exc:
        raise KeyFileError("The value is not a valid age private key.") from exc


def read_identity(path: Path) -> x25519.Identity | None:
    """Return the active identity, or None while no key file exists."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]
    if not lines:
        raise KeyFileError("The key file is empty.")
    return identity_from_text(lines[0])


def write_identity_atomic(path: Path, identity: x25519.Identity) -> None:
    """Replace the key file in one rename, so a reader sees the old or the new key, never a partial one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".age-key-")
    try:
        os.fchmod(descriptor, KEY_FILE_MODE)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(str(identity) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def encrypt(plaintext: bytes, recipient: str) -> bytes:
    return pyrage.encrypt(plaintext, [x25519.Recipient.from_str(recipient)])


def decrypt(ciphertext: bytes, identity: x25519.Identity) -> bytes:
    return pyrage.decrypt(ciphertext, [identity])
