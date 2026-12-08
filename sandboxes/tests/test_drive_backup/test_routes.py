"""HTTP routes for Drive connection, manual backup, and the reviewed restore flow."""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sandbox._auth import check_authentication
from sandbox.apps._store import FactoryStateStore
from sandbox.drive_backup import (
    DriveBackupService,
)
from sandbox.drive_backup import (
    create_router as create_drive_router,
)
from sandbox.t3_usage import T3UsageStore
from sandbox.t3_usage import create_router as create_t3_router

from .support import PASSPHRASE, FakeDrive, MemoryCipher, seed_usage


def basic() -> dict[str, str]:
    token = base64.b64encode(b"operator:secret-pw").decode()
    return {"Authorization": f"Basic {token}"}


def make_app(tmp_path: Path):
    store = FactoryStateStore(tmp_path)
    fake = FakeDrive()
    service = DriveBackupService(
        store,
        cipher=MemoryCipher(),
        client_factory=lambda _id, _secret: fake,
    )
    service.save_client("client-id.apps.googleusercontent.com", "client-secret")
    app = FastAPI()
    app.include_router(
        create_drive_router(lambda: service, management_permission=check_authentication)
    )
    app.include_router(
        create_t3_router(
            lambda: T3UsageStore(tmp_path),
            management_permission=check_authentication,
            secret_getter=lambda: "secret",
        )
    )
    return app, fake, service


def test_management_routes_require_basic_auth_and_callback_uses_oauth_state(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret-pw")
    monkeypatch.setenv("APPS_BASE_DOMAIN", "factory.example")
    app, fake, service = make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/drive-backup/status").status_code == 401
        assert (
            client.get("/api/drive-backup/status", headers=basic()).status_code == 200
        )

        connected = client.post("/api/drive-backup/connect", headers=basic())
        assert connected.status_code == 200
        assert "state=" in connected.json()["authorize_url"]

        callback = client.get(
            f"/api/drive-backup/callback?code=code&state={fake.last_state}",
            follow_redirects=False,
        )
        assert callback.status_code == 303
        assert "drive=connected" in callback.headers["location"]
        assert service.status()["connected"] is True

        denied = client.get(
            "/api/drive-backup/callback?code=code&state=wrong", follow_redirects=False
        )
        assert denied.status_code == 303
        assert "drive=error" in denied.headers["location"]


def test_backup_endpoint_starts_a_run_and_reveals_the_recovery_passphrase(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret-pw")
    monkeypatch.setenv("APPS_BASE_DOMAIN", "factory.example")
    app, fake, service = make_app(tmp_path)
    with TestClient(app) as client:
        fake.last_state = ""
        client.post("/api/drive-backup/connect", headers=basic())
        client.get(
            f"/api/drive-backup/callback?code=code&state={fake.last_state}",
            follow_redirects=False,
        )
        seed_usage(tmp_path)
        started = client.post("/api/drive-backup/backup", headers=basic())
        assert started.status_code == 200
        deadline = time.time() + 5
        while service.status()["running"] and time.time() < deadline:
            time.sleep(0.02)
        assert service.status()["last_success_at"]
        assert fake.files

        passphrase = client.post(
            "/api/drive-backup/recovery-passphrase", headers=basic()
        )
        assert passphrase.status_code == 200
        assert len(passphrase.json()["passphrase"]) >= 12


def test_uploaded_restore_preview_pauses_writer_uploads_until_confirm_or_cancel(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret-pw")
    monkeypatch.setenv("APPS_BASE_DOMAIN", "factory.example")
    app, _fake, _service = make_app(tmp_path)
    with TestClient(app) as client:
        source = seed_usage(tmp_path / "source", "restored")
        archive = tmp_path / "restore.tar.gz.age"
        source.backup_archive(archive, PASSPHRASE)
        body = archive.read_bytes()

        token_response = client.post(
            "/api/t3-usage/tokens",
            json={"sandbox_name": "box", "endpoint": "http://127.0.0.1:8000"},
            headers=basic(),
        )
        writer = token_response.json()["T3_USAGE_WRITER_ID"]
        bearer = {"Authorization": f"Bearer {token_response.json()['T3_USAGE_TOKEN']}"}
        delta = json.dumps({"version": 17, "value": "live", "files": {}}).encode()
        path = f"cache/deltas/{writer}.json"
        assert (
            client.put(
                f"/api/t3-usage/files/{path}", content=delta, headers=bearer
            ).status_code
            == 200
        )

        preview = client.post(
            "/api/drive-backup/restore/upload",
            content=body,
            headers={
                **basic(),
                "X-Backup-Passphrase": PASSPHRASE,
                "X-Backup-Filename": "restore.tar.gz.age",
            },
        )
        assert preview.status_code == 200, preview.text
        token = preview.json()["token"]

        blocked = client.put(
            f"/api/t3-usage/files/{path}", content=delta, headers=bearer
        )
        assert blocked.status_code == 503
        assert blocked.headers["Retry-After"] == "30"

        assert (
            client.post(
                "/api/drive-backup/restore/cancel",
                json={"token": token},
                headers=basic(),
            ).status_code
            == 200
        )
        assert (
            client.put(
                f"/api/t3-usage/files/{path}", content=delta, headers=bearer
            ).status_code
            == 200
        )

        preview = client.post(
            "/api/drive-backup/restore/upload",
            content=body,
            headers={
                **basic(),
                "X-Backup-Passphrase": PASSPHRASE,
                "X-Backup-Filename": "restore.tar.gz.age",
            },
        )
        token = preview.json()["token"]
        restored = client.post(
            "/api/drive-backup/restore/confirm", json={"token": token}, headers=basic()
        )
        assert restored.status_code == 200
        assert restored.json()["restored"] is True
        status = client.get("/api/t3-usage/status", headers=basic()).json()
        assert status["files"] >= 2


def test_invalid_upload_is_rejected_without_touching_live_usage(tmp_path, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret-pw")
    monkeypatch.setenv("APPS_BASE_DOMAIN", "factory.example")
    app, _fake, _service = make_app(tmp_path)
    seed_usage(tmp_path, "live")
    with TestClient(app) as client:
        response = client.post(
            "/api/drive-backup/restore/upload",
            content=b"not an archive",
            headers={**basic(), "X-Backup-Passphrase": PASSPHRASE},
        )
        assert response.status_code == 400
        assert (
            json.loads((tmp_path / "t3-usage/cache/deltas/writer-a.json").read_text())[
                "value"
            ]
            == "live"
        )
