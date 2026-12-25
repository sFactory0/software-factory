"""The active age identity for this process, guarded by one lock (ADR 0241).

Decryption and rotation share the lock, so a reader never decrypts with a key that rotation has
already retired. Only one API process may hold the keyring; the service runs a single worker.
"""

from __future__ import annotations

from pathlib import Path
import threading

from pyrage import x25519

from secrets_store_api import _crypto


class KeyNotActive(RuntimeError):
    """No key file exists yet, so nothing can be decrypted or encrypted."""


class KeyRing:
    def __init__(self, key_path: Path) -> None:
        self.path = key_path
        self.lock = threading.RLock()
        self._identity = _crypto.read_identity(key_path)

    @property
    def active(self) -> bool:
        return self._identity is not None

    @property
    def identity(self) -> x25519.Identity:
        if self._identity is None:
            raise KeyNotActive("No age key is active. Generate a key and activate it first.")
        return self._identity

    @property
    def recipient(self) -> str:
        return _crypto.recipient_of(self.identity)

    def install(self, identity: x25519.Identity) -> None:
        """Write the new key file, then make it the in-memory key. Callers hold `lock`."""
        with self.lock:
            _crypto.write_identity_atomic(self.path, identity)
            self._identity = identity
