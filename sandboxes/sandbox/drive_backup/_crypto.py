"""Symmetric at-rest protection for the Drive refresh token and backup passphrase.

The key lives in a mode-0600 file beside the state directory, never in ``factory.db``. Losing the file makes the
stored Drive connection unusable, which is the intended consequence: a copy of the database alone cannot reach the
operator's Drive or decrypt the archives.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path

from sandbox.age_passphrase import decrypt, encrypt

KEY_FILE_NAME = ".drive-backup.key"


class BackupCryptoError(RuntimeError):
    """The local key file is missing, unreadable, or cannot decrypt a stored value."""


class KeyFileCipher:
    def __init__(self, state_root: Path | str, *, key_path: Path | None = None) -> None:
        self.state_root = Path(state_root)
        self.key_path = key_path or self.state_root / KEY_FILE_NAME
        self._key: str | None = None

    def _load_key(self) -> str:
        if self._key:
            return self._key
        try:
            if self.key_path.is_file():
                key = self.key_path.read_text(encoding="utf-8").strip()
                if len(key) < 32:
                    raise BackupCryptoError("The local Drive backup key is invalid.")
                os.chmod(self.key_path, 0o600)
            else:
                key = secrets.token_urlsafe(48)
                self.state_root.mkdir(parents=True, exist_ok=True, mode=0o700)
                fd = os.open(
                    self.key_path,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    0o600,
                )
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as handle:
                        handle.write(key + "\n")
                        handle.flush()
                        os.fsync(handle.fileno())
                except Exception:
                    self.key_path.unlink(missing_ok=True)
                    raise
        except BackupCryptoError:
            raise
        except OSError as exc:
            raise BackupCryptoError(
                "The local Drive backup key is unavailable."
            ) from exc
        self._key = key
        return key

    def encrypt_text(self, value: str) -> str:
        try:
            return encrypt(
                value.encode("utf-8"), self._load_key(), armored=True
            ).decode("ascii")
        except BackupCryptoError:
            raise
        except Exception as exc:
            raise BackupCryptoError(
                "A Drive credential could not be protected."
            ) from exc

    def decrypt_text(self, value: str | None) -> str | None:
        if not value:
            return None
        try:
            return decrypt(value.encode("ascii"), self._load_key()).decode("utf-8")
        except BackupCryptoError:
            raise
        except Exception as exc:
            raise BackupCryptoError(
                "A stored Drive credential could not be opened."
            ) from exc
