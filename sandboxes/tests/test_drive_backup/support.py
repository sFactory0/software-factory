"""Scripted Google Drive client and synthetic usage fixtures for the backup tests."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from pathlib import Path

from sandbox.apps._store import FactoryStateStore
from sandbox.drive_backup import DriveBackupService
from sandbox.drive_backup._google import SCOPE, DriveUnavailable
from sandbox.t3_usage import T3UsageStore

FIXED = datetime(2026, 12, 8, 0, 0, tzinfo=UTC)
PASSPHRASE = "correct horse battery staple"


class MemoryCipher:
    """Fast stand-in for the at-rest key file in service tests that do not exercise encryption."""

    def encrypt_text(self, value: str) -> str:
        return "mem:" + base64.urlsafe_b64encode(value.encode()).decode()

    def decrypt_text(self, value: str | None) -> str | None:
        if not value:
            return None
        return base64.urlsafe_b64decode(value.removeprefix("mem:")).decode()


def fast_archive_encrypt(data: bytes, passphrase: str, *, armored: bool = False) -> bytes:
    """An opaque stand-in for the archive's age encryption, for tests about retention, retries or the schedule.

    The real encryption stays covered by test_service.py::test_backup_uploads_an_encrypted_complete_archive_and_updates_status
    and by the restore tests, which open real archives.
    """
    return b"opaque-archive"


class FakeDrive:
    def __init__(self) -> None:
        self.folder = {
            "id": "folder-1",
            "name": "Software Factory Backups",
            "url": "https://drive.example/folder-1",
        }
        self.files: list[dict] = []
        self.data: dict[str, bytes] = {}
        self.deleted: list[str] = []
        self.fail_upload = False
        self.fail_list = False
        self.refresh_token: str | None = None
        self.revoked = False
        self.last_state = ""
        self._sequence = 0

    def authorize_url(self, redirect_uri: str, state: str, verifier: str) -> str:
        self.last_state = state
        return f"https://accounts.example/auth?state={state}"

    def exchange_code(self, code: str, redirect_uri: str, verifier: str) -> dict:
        self.refresh_token = "refresh-token"
        return {"refresh_token": "refresh-token", "scope": SCOPE}

    def set_refresh_token(self, token: str) -> None:
        self.refresh_token = token

    def get_account(self) -> dict:
        return {"email": "operator@example.com", "name": "Operator"}

    def ensure_folder(self, name: str = "") -> dict:
        return dict(self.folder)

    def list_archives(self, folder_id: str) -> list[dict]:
        if self.fail_list:
            raise DriveUnavailable("Drive list unavailable.")
        return [dict(item) for item in self.files]

    def upload_archive(self, folder_id: str, name: str, data: bytes) -> dict:
        if self.fail_upload:
            raise DriveUnavailable("Drive upload unavailable.")
        self._sequence += 1
        item = {
            "id": f"file-{self._sequence}",
            "name": name,
            "size": len(data),
            "created_time": f"2026-12-08T{self._sequence:02d}:00:00Z",
            "md5_checksum": "",
            "parents": [folder_id],
            "app_properties": {},
        }
        self.files.append(item)
        self.data[item["id"]] = data
        return dict(item)

    def download_archive(self, folder_id: str, file_id: str) -> tuple[dict, bytes]:
        item = next(item for item in self.files if item["id"] == file_id)
        return dict(item), self.data[file_id]

    def delete_archive(self, folder_id: str, file_id: str) -> None:
        self.deleted.append(file_id)
        self.files = [item for item in self.files if item["id"] != file_id]
        self.data.pop(file_id, None)

    def revoke(self) -> None:
        self.revoked = True

    def close(self) -> None:
        pass


def seed_usage(root: Path, value: str = "one") -> T3UsageStore:
    usage = T3UsageStore(root)
    usage.put_writer_file(
        "writer-a",
        "cache/deltas/writer-a.json",
        json.dumps(
            {"version": 17, "value": value, "files": {}, "models": [], "sessions": []}
        ).encode(),
    )
    return usage


def configured(tmp_path: Path, *, real_cipher: bool = False):
    store = FactoryStateStore(tmp_path)
    fake = FakeDrive()
    service = DriveBackupService(
        store,
        cipher=None if real_cipher else MemoryCipher(),
        client_factory=lambda _id, _secret: fake,
        now=lambda: FIXED,
    )
    service.save_client("client-id.apps.googleusercontent.com", "client-secret")
    service.begin_connect()
    service.complete_connect("code", fake.last_state)
    return store, fake, service
