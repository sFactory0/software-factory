"""A Staging Factory fences host-wide background workers by default (ADR 0184)."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from sandbox.apps import set_default_store
from sandbox.server import background_workers_enabled, create_server_app
from sandbox.t3_pairing._host import generate_host_t3_link, list_host_t3_links


def test_host_t3_is_fenced_in_staging(monkeypatch):
    monkeypatch.setenv("FACTORY_INSTANCE_ROLE", "staging")
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")
    links = list_host_t3_links()
    assert links.available is False
    assert "disabled in the Staging Factory" in (links.reason or "")
    try:
        generate_host_t3_link()
    except Exception as exc:  # noqa: BLE001 - HTTPException carries the status
        assert getattr(exc, "status_code", None) == 409
    else:
        raise AssertionError("staging generated a Factory Host T3 pairing link")


def test_background_workers_follow_the_instance_role(monkeypatch):
    # An unset role is refused, never treated as the Production Factory (issue #765, decision 4).
    monkeypatch.delenv("FACTORY_INSTANCE_ROLE", raising=False)
    with pytest.raises(RuntimeError, match="FACTORY_INSTANCE_ROLE is not set"):
        background_workers_enabled()
    monkeypatch.setenv("FACTORY_INSTANCE_ROLE", "live")
    assert background_workers_enabled() is True
    monkeypatch.setenv("FACTORY_INSTANCE_ROLE", "staging")
    assert background_workers_enabled() is False
    monkeypatch.setenv("FACTORY_STAGING_BACKGROUND_WORKERS", "1")
    assert background_workers_enabled() is True
    monkeypatch.setenv("FACTORY_INSTANCE_ROLE", "live")
    monkeypatch.setenv("FACTORY_STAGING_BACKGROUND_WORKERS", "0")
    assert background_workers_enabled() is True


def test_staging_lifespan_skips_quota_drive_and_t3_connect_workers(tmp_path: Path):
    env = {
        "FACTORY_INSTANCE_ROLE": "staging",
        "FACTORY_DATA_DIR": str(tmp_path / "preview-data"),
        "WEB_UI_USERNAME": "operator",
        "WEB_UI_PASSWORD": "private-password",
        "APPS_BASE_DOMAIN": "apps.example.com",
    }
    try:
        with patch.dict(os.environ, env, clear=True), \
                patch("sandbox.server.start_t3_connect_worker") as connect, \
                patch("sandbox.server.start_quota_scheduler") as quota, \
                patch("sandbox.server.start_drive_backup_worker") as drive, \
                patch("sandbox.server.start_device_signins_worker", return_value=lambda: None) as signins, \
                TestClient(create_server_app(db_path=tmp_path / "factory.db")):
            connect.assert_not_called()
            quota.assert_not_called()
            drive.assert_not_called()
            signins.assert_called_once()
    finally:
        set_default_store(None)
