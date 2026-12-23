"""The bootstrap boundary keeps runtime secrets out of new deployment snapshots."""

import json

from sandbox.bootstrap_config import DEPLOYMENT_KEYS, deployment_values
from sandbox.config import collect_control_plane_secrets_dict, resolve_factory_endpoint
from sandbox.deployments._configuration import write_snapshot
from sandbox.deployment_host import SnapshotStore


def test_collection_and_host_snapshot_never_carry_runtime_credentials(tmp_path, monkeypatch):
    source = {
        "WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "deployment-password", "GH_TOKEN": "deployment-token",
        "MODAL_TOKENS": "private-modal-profiles", "AGE_PRIVATE_KEY": "private-age-key", "ANTIGRAVITY_TOKENS": "private-sign-ins",
        "CLOUDFLARE_TUNNEL_TOKEN": "private-tunnel", "OPENCODE_GO_API_KEY": "private-provider", "CODEX_STATUS_SECRET": "private-status",
        "DEFAULT_TIMEZONE": "UTC", "UNKNOWN_SECRET": "private-unknown",
    }
    (tmp_path / ".env").write_text("\n".join(f"{key}={value}" for key, value in source.items()))
    for key in set(source) | DEPLOYMENT_KEYS:
        monkeypatch.delenv(key, raising=False)
    collected = collect_control_plane_secrets_dict(repo_root=tmp_path, env={}, provenance={})
    assert collected == {key: source[key] for key in ("WEB_UI_USERNAME", "WEB_UI_PASSWORD", "GH_TOKEN")}
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    stored = SnapshotStore().get(write_snapshot(source))
    assert stored == deployment_values(source)
    assert "private-" not in json.dumps(stored)


def test_host_endpoint_is_derived_and_local_factory_keeps_its_loopback_url(monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.delenv("FACTORY_LOCAL_FACTORY", raising=False)
    config = {"APPS_BASE_DOMAIN": "apps.example.com", "MODAL_SANDBOX_ENDPOINT_URL": "https://stale.example.com"}
    assert resolve_factory_endpoint(config) == "https://api.apps.example.com"
    monkeypatch.setenv("FACTORY_LOCAL_FACTORY", "1")
    assert resolve_factory_endpoint({**config, "MODAL_SANDBOX_ENDPOINT_URL": "http://127.0.0.1:8000"}) == "http://127.0.0.1:8000"


def test_removed_resource_plane_aliases_are_never_used(monkeypatch):
    import pytest
    from sandbox.db_host_client import resolve_db_host_config
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    for key in ("RESOURCE_PLANE_DOMAIN", "RESOURCE_PLANE_URL", "RESOURCE_PLANE_ADMIN_TOKEN", "RESOURCE_PLANE_TOKEN", "APPS_BASE_DOMAIN"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DB_HOST_DOMAIN", "retired.example.com")
    monkeypatch.setenv("DB_HOST_ADMIN_TOKEN", "retired-token")
    with pytest.raises(ValueError, match="domain"):
        resolve_db_host_config()


def test_local_state_uses_the_documented_data_directory(monkeypatch, tmp_path):
    from sandbox.apps._sqlite import resolve_state_paths
    for key in ("FACTORY_STATE_DIR", "FACTORY_STATE_DB_PATH"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path / "factory"))
    assert resolve_state_paths() == (tmp_path / "factory", tmp_path / "factory" / "factory.db")


def test_fresh_backend_boots_with_bootstrap_configuration_only(tmp_path):
    import os
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from sandbox.apps._store import set_default_store
    from sandbox.server import create_server_app
    # Bootstrap configuration names the stack's role and data directory explicitly; nothing else is defaulted (issue #765).
    bootstrap = {
        "WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "private-password", "APPS_BASE_DOMAIN": "apps.example.com",
        "FACTORY_INSTANCE_ROLE": "live", "FACTORY_DATA_DIR": str(tmp_path / "factory"),
    }
    try:
        with patch.dict(os.environ, bootstrap, clear=True), \
             patch("sandbox.server.start_t3_connect_worker", return_value=lambda: None), \
             patch("sandbox.server.start_quota_scheduler", return_value=lambda: None), \
             patch("sandbox.server.set_launch_dispatcher"), patch("sandbox.server.set_refresh_dispatcher"), \
             TestClient(create_server_app(db_path=tmp_path / "factory.db")) as client:
            client.auth = ("operator", "private-password")
            assert client.get("/health").status_code == 200
            listing = client.get("/api/host-config")
            assert listing.status_code == 200
            assert all(not row["configured"] for row in listing.json()["credentials"])
            assert client.get("/api/host-config/modal-profiles").json()["profiles"] == []
    finally:
        set_default_store(None)
