"""Key activation, pending keys and age key rotation (ADR 0241).

Rotation re-encrypts every record in one database transaction, verifies each new ciphertext decrypts
under the new key before commit, and only then replaces the key file. A crash between the commit and
the key-file swap leaves the new ciphertext in the database and the old key on disk; the new key the
operator copied recovers it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import threading
import time
from typing import Callable

from pyrage import x25519

from secrets_store_api import _crypto
from secrets_store_api._keyring import KeyRing
from secrets_store_api._store import SecretsStore, append_change

PENDING_TTL_SECONDS = 30 * 60
BACKUP_WINDOW_SECONDS = 30 * 60


class PendingKeyError(RuntimeError):
    """No generated key matches the recipient the operator confirmed."""


class KeyAlreadyActive(RuntimeError):
    """Activation is for the first key only; rotation replaces an active key."""


class BackupRequired(RuntimeError):
    """Rotation needs a backup taken within the last 30 minutes, so an interrupted rotation loses nothing."""


class RotationFailed(RuntimeError):
    """A record failed to re-encrypt or verify. The transaction rolled back; nothing changed."""


class RotationIncomplete(RuntimeError):
    """Records were re-encrypted, but the key file could not be replaced. Recover with the copied key."""


@dataclass(frozen=True)
class _Pending:
    identity: x25519.Identity
    created_at: float


class PendingKeys:
    """Keys shown once to the operator and not used until confirmed. Held in memory only, with a TTL."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._pending: _Pending | None = None

    def generate(self) -> tuple[str, str]:
        identity = _crypto.generate_identity()
        with self._lock:
            self._pending = _Pending(identity=identity, created_at=self._clock())
        return _crypto.recipient_of(identity), str(identity)

    def matching(self, recipient: str) -> x25519.Identity:
        with self._lock:
            pending = self._pending
        if pending is None or self._clock() - pending.created_at > PENDING_TTL_SECONDS:
            raise PendingKeyError("Generate a key first; a pending key expires after 30 minutes.")
        if _crypto.recipient_of(pending.identity) != recipient:
            raise PendingKeyError("The confirmed recipient does not match the generated key.")
        return pending.identity

    def clear(self) -> None:
        with self._lock:
            self._pending = None


def activate(store: SecretsStore, keyring: KeyRing, identity: x25519.Identity, *, actor: str) -> None:
    """Install the first key. Only an empty store may take one, so no record is left undecryptable."""
    with keyring.lock:
        if keyring.active:
            raise KeyAlreadyActive("An age key is already active. Rotate it instead.")
        if store.has_records():
            raise KeyAlreadyActive("Records exist without an active key; restore the key file before activating.")
        keyring.install(identity)
    store.log("activate", actor, detail="first age key installed")


def rotate(store: SecretsStore, keyring: KeyRing, identity: x25519.Identity, *, actor: str) -> int:
    """Re-encrypt every record to `identity`, then replace the key file. Returns the record count."""
    new_recipient = _crypto.recipient_of(identity)
    with keyring.lock:
        old_identity = keyring.identity
        last_backup = store.last_backup_at()
        if last_backup is None or (datetime.now(UTC) - last_backup).total_seconds() > BACKUP_WINDOW_SECONDS:
            raise BackupRequired("Download a backup in the last 30 minutes before rotating the key.")
        with store.database.transaction() as conn:
            rows = conn.execute(
                "SELECT repository, kind, path, ciphertext FROM records ORDER BY repository, kind, path"
            ).fetchall()
            staged: list[tuple[bytes, str, str, str]] = []
            for repository, kind, name, ciphertext in rows:
                label = f"{repository} {kind} {name}"
                try:
                    plaintext = _crypto.decrypt(bytes(ciphertext), old_identity)
                except Exception as exc:
                    raise RotationFailed(f"{label} does not decrypt with the active key; nothing changed.") from exc
                fresh = _crypto.encrypt(plaintext, new_recipient)
                try:
                    verified = _crypto.decrypt(fresh, identity) == plaintext
                except Exception:
                    verified = False
                if not verified:
                    raise RotationFailed(f"{label} did not verify under the new key; nothing changed.")
                staged.append((fresh, repository, kind, name))
            conn.executemany(
                "UPDATE records SET ciphertext = ? WHERE repository = ? AND kind = ? AND path = ?", staged
            )
            append_change(
                conn,
                repository="",
                kind="",
                name="",
                action="rotate",
                actor=actor,
                detail=f"{len(staged)} records re-encrypted",
            )
        try:
            keyring.install(identity)
        except OSError as exc:
            raise RotationIncomplete(
                "Records were re-encrypted but the key file could not be replaced. "
                "Restore the key file from the new key you copied before using the store."
            ) from exc
    return len(staged)
