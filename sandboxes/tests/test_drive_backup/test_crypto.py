"""The Drive connection key file is outside SQLite, private, and round-trips only with its own key."""

from __future__ import annotations

import pytest
from sandbox.drive_backup._crypto import BackupCryptoError, KeyFileCipher

pytestmark = pytest.mark.slow_sandbox


def test_key_file_is_created_private_and_round_trips(tmp_path):
    cipher = KeyFileCipher(tmp_path)
    encrypted = cipher.encrypt_text("refresh-token-value")
    assert "refresh-token-value" not in encrypted
    key_path = tmp_path / ".drive-backup.key"
    assert key_path.is_file()
    assert key_path.stat().st_mode & 0o777 == 0o600
    assert cipher.decrypt_text(encrypted) == "refresh-token-value"


def test_a_different_key_file_cannot_decrypt_the_record(tmp_path):
    encrypted = KeyFileCipher(tmp_path / "first").encrypt_text("refresh-token-value")
    other = KeyFileCipher(tmp_path / "second")
    with pytest.raises(BackupCryptoError):
        other.decrypt_text(encrypted)
