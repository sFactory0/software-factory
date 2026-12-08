"""Drive backup service: connection, archive, retention, retries, and safe restore."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from sandbox.age_passphrase import NotDecryptable, decrypt
from sandbox.drive_backup import _state
from sandbox.drive_backup._google import archive_name
from sandbox.t3_usage import UsageStoreBusy

from .support import FIXED, PASSPHRASE, configured, seed_usage


def test_connect_stores_encrypted_connection_and_reveals_recovery_passphrase(tmp_path):
    store, fake, service = configured(tmp_path, real_cipher=True)
    status = service.status()
    assert status["configured"] is True
    assert status["connected"] is True
    assert status["account"]["email"] == "operator@example.com"
    assert status["folder"]["id"] == "folder-1"
    assert status["recovery_passphrase_set"] is True

    record = _state.read(store)
    assert "refresh-token" not in (record.refresh_token_encrypted or "")
    assert "correct horse" not in (record.passphrase_encrypted or "")
    assert (tmp_path / ".drive-backup.key").stat().st_mode & 0o777 == 0o600
    assert len(service.recovery_passphrase()) >= 12
    assert fake.refresh_token == "refresh-token"


def test_status_never_carries_a_token_or_passphrase_and_disconnect_stops_future_runs(tmp_path):
    store, fake, service = configured(tmp_path)
    passphrase = service.recovery_passphrase()
    text = json.dumps(service.status())
    assert "refresh-token" not in text
    assert "client-secret" not in text
    assert passphrase not in text

    disconnected = service.disconnect()
    assert disconnected["connected"] is False
    assert fake.revoked is True
    assert disconnected["recovery_passphrase_set"] is True
    assert service.tick(datetime(2026, 12, 9, 3, 5, tzinfo=UTC)) is None
    assert fake.files == []


def test_backup_uploads_an_encrypted_complete_archive_and_updates_status(tmp_path):
    _store, fake, service = configured(tmp_path)
    seed_usage(tmp_path, "complete")
    service.run_backup()
    status = service.status()
    assert status["last_success_at"]
    assert status["last_archive"]["name"].startswith("software-factory-usage-")
    assert len(fake.files) == 1

    plain = decrypt(fake.data[fake.files[0]["id"]], service.recovery_passphrase())
    import io
    import tarfile

    with tarfile.open(fileobj=io.BytesIO(plain), mode="r:gz") as tar:
        names = tar.getnames()
    assert "cache/deltas/writer-a.json" in names
    assert ".usage-layout" in names


def test_retention_keeps_only_thirty_successful_snapshots(tmp_path):
    _store, fake, service = configured(tmp_path)
    fake.files = [
        {
            "id": f"old-{index}",
            "name": archive_name(FIXED - timedelta(days=index + 1)),
            "size": 1,
            "created_time": (FIXED - timedelta(days=index + 1)).isoformat(),
            "md5_checksum": "",
        }
        for index in range(35)
    ]
    seed_usage(tmp_path)
    service.run_backup()
    assert len(fake.files) == 30
    assert len(fake.deleted) == 6
    assert service.status()["archive_count"] == 30


def test_failure_preserves_previous_backups_and_schedules_a_retry(tmp_path):
    _store, fake, service = configured(tmp_path)
    fake.files = [
        {
            "id": "previous",
            "name": archive_name(FIXED),
            "size": 1,
            "created_time": "2026-12-01T00:00:00Z",
        }
    ]
    fake.fail_upload = True
    seed_usage(tmp_path)
    service.run_backup()
    status = service.status()
    assert status["failure_count"] == 1
    assert "unavailable" in status["last_error"].lower()
    assert status["next_attempt_at"]
    assert [item["id"] for item in fake.files] == ["previous"]
    assert fake.deleted == []


def test_scheduler_is_due_after_three_utc_and_catches_up_after_downtime(tmp_path):
    store, fake, service = configured(tmp_path)
    seed_usage(tmp_path)

    def set_old(current: _state.DriveBackupRecord) -> None:
        current.last_success_at = "2026-12-07T03:00:00Z"
        current.next_attempt_at = None

    _state.modify(store, set_old)
    assert service.tick(datetime(2026, 12, 8, 2, 0, tzinfo=UTC)) is None
    result = service.tick(datetime(2026, 12, 8, 3, 5, tzinfo=UTC))
    assert result is not None
    assert len(fake.files) == 1


def test_restore_preview_pauses_writes_and_confirm_replaces_only_after_review(tmp_path):
    _store, fake, service = configured(tmp_path)
    live = seed_usage(tmp_path, "live")

    source_root = tmp_path / "source"
    source = seed_usage(source_root, "restored")
    archive = tmp_path / "restore.tar.gz.age"
    source.backup_archive(archive, PASSPHRASE)
    fake.files = [
        {
            "id": "restore-1",
            "name": archive_name(FIXED),
            "size": archive.stat().st_size,
            "created_time": "2026-12-01T00:00:00Z",
        }
    ]
    fake.data["restore-1"] = archive.read_bytes()

    preview = service.preview_from_drive("restore-1", PASSPHRASE)
    assert preview["summary"]["file_count"] >= 2
    assert "live" in (tmp_path / "t3-usage/cache/deltas/writer-a.json").read_text()

    with pytest.raises(UsageStoreBusy):
        live.put_writer_file(
            "writer-a",
            "cache/deltas/writer-a.json",
            json.dumps({"version": 17, "value": "blocked", "files": {}}).encode(),
        )

    service.confirm_restore(preview["token"])
    assert "restored" in (tmp_path / "t3-usage/cache/deltas/writer-a.json").read_text()
    live.put_writer_file(
        "writer-a",
        "cache/deltas/writer-a.json",
        json.dumps({"version": 17, "value": "after", "files": {}}).encode(),
    )


def test_invalid_or_cancelled_restore_leaves_live_usage_untouched(tmp_path):
    _store, fake, service = configured(tmp_path)
    live = seed_usage(tmp_path, "live")
    fake.files = [
        {
            "id": "bad",
            "name": archive_name(FIXED),
            "size": 3,
            "created_time": "2026-12-01T00:00:00Z",
        }
    ]
    fake.data["bad"] = b"not an archive"

    with pytest.raises(NotDecryptable):
        service.preview_from_drive("bad", PASSPHRASE)
    assert "live" in (tmp_path / "t3-usage/cache/deltas/writer-a.json").read_text()
    live.put_writer_file(
        "writer-a",
        "cache/deltas/writer-a.json",
        json.dumps({"version": 17, "value": "after-invalid", "files": {}}).encode(),
    )

    source_root = tmp_path / "source"
    source = seed_usage(source_root, "restored")
    archive = tmp_path / "restore.tar.gz.age"
    source.backup_archive(archive, PASSPHRASE)
    fake.files = [
        {
            "id": "restore-1",
            "name": archive_name(FIXED),
            "size": archive.stat().st_size,
            "created_time": "2026-12-01T00:00:00Z",
        }
    ]
    fake.data["restore-1"] = archive.read_bytes()
    preview = service.preview_from_drive("restore-1", PASSPHRASE)
    service.cancel_restore(preview["token"])
    assert (
        "after-invalid"
        in (tmp_path / "t3-usage/cache/deltas/writer-a.json").read_text()
    )
    live.put_writer_file(
        "writer-a",
        "cache/deltas/writer-a.json",
        json.dumps({"version": 17, "value": "after-cancel", "files": {}}).encode(),
    )
