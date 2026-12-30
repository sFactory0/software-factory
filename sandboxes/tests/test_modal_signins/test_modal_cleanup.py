"""The retired Modal working-Volume cleanup targets only Codex/Claude names, and legacy paths are gone."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sandbox.apps._store import FactoryStateStore
from sandbox.host_config import _state
from sandbox.host_config._state import CREDENTIALS_RECORD, ModalProfileEntry, Record, SETTINGS_RECORD
from sandbox.modal_signins._cleanup import (
    ProfileScope,
    clear_targets,
    configured_scopes,
    find_targets,
    inventory_report,
    retired_prefixes,
    retired_volume_names,
)

pytestmark = pytest.mark.slow_sandbox


def _save_setting(store, name: str, value: str) -> None:
    def transition(record: Record) -> None:
        record.seeded.append(name)
        record.entries[name] = _state.Entry(value=value)
    _state.modify(store, SETTINGS_RECORD, transition)


def _add_profile(store, name: str, environment: str) -> None:
    def transition(record: Record) -> None:
        record.modal_seeded = True
        record.modal_profiles.append(ModalProfileEntry(
            name=name, token_id="ak-id", token_secret="as-secret", environment=environment, default=True,
        ))
    _state.modify(store, CREDENTIALS_RECORD, transition)


def test_retired_prefixes_read_stored_legacy_settings_environment_and_defaults(tmp_path):
    store = FactoryStateStore(tmp_path)
    assert retired_prefixes(store, {}) == {"codex": "factory-codex", "claude": "factory-claude"}
    _save_setting(store, "codex_pool_prefix", "custom-codex")
    assert retired_prefixes(store, {"CLAUDE_PROFILE_VOLUME_PREFIX": "env-claude"}) == {
        "codex": "custom-codex", "claude": "env-claude",
    }


def test_inventory_targets_only_exact_retired_slot_volume_names(tmp_path):
    store = FactoryStateStore(tmp_path)
    _add_profile(store, "work", "dev")
    _save_setting(store, "codex_pool_prefix", "my-codex")
    scopes = configured_scopes(store, environ={}, client_builder=lambda entry: f"client-{entry.name}")
    assert scopes == [ProfileScope("work", "dev", "client-work")]
    volumes = [
        "my-codex-a", "my-codex-c", "factory-claude-a", "factory-claude-b",
        "t3code-usage-v2", "my-codex", "my-codex-a-extra", "factory-codex-a",
    ]

    def lister(scope: ProfileScope):
        assert scope.environment == "dev" and scope.client == "client-work"
        return volumes

    prefixes = retired_prefixes(store, {})
    targets, views = find_targets(scopes, prefixes, lister)
    report = inventory_report(prefixes, scopes, targets, views)

    assert [name for _, name in targets] == ["factory-claude-a", "factory-claude-b", "my-codex-a", "my-codex-c"]
    assert report["dry_run"] is True
    assert report["targets"] == [
        {"profile": "work", "environment": "dev", "volume": name}
        for name in ("factory-claude-a", "factory-claude-b", "my-codex-a", "my-codex-c")
    ]
    assert report["profiles"][0]["volumes"] == sorted(volumes)
    assert "t3code-usage-v2" not in retired_volume_names(prefixes)


def test_clear_targets_deletes_only_the_listed_targets_and_reports_errors():
    scopes = [ProfileScope("work", "dev", "client")]
    deleted = []

    def delete(scope: ProfileScope, name: str):
        if name.endswith("-b"):
            raise RuntimeError("busy")
        deleted.append((scope.profile, name))

    targets = [(scopes[0], "factory-codex-a"), (scopes[0], "factory-codex-b")]
    cleared, errors = clear_targets(targets, delete)
    assert deleted == [("work", "factory-codex-a")]
    assert cleared == [{"profile": "work", "environment": "dev", "volume": "factory-codex-a"}]
    assert errors == [{"profile": "work", "environment": "dev", "volume": "factory-codex-b", "error": "RuntimeError: busy"}]


def test_the_cleanup_script_inventories_by_default_and_deletes_with_delete(tmp_path, monkeypatch, capsys):
    from scripts import clear_modal_signin_volumes as cleanup_script

    db_path = tmp_path / "state.db"
    store = FactoryStateStore(db_path=db_path)
    _add_profile(store, "work", "dev")
    monkeypatch.setattr(cleanup_script, "configured_scopes",
                        lambda store, environ=None: [ProfileScope("work", "dev", "client")])
    monkeypatch.setattr(cleanup_script, "_list_volume_names", lambda scope: ["factory-codex-a", "factory-codex-c", "t3code-usage-v2"])
    deleted = []

    def delete(scope: ProfileScope, name: str):
        deleted.append(name)

    monkeypatch.setattr(cleanup_script, "_delete_volume", delete)

    assert cleanup_script.main(["--db-path", str(db_path), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["dry_run"] is True and deleted == []
    assert [item["volume"] for item in report["targets"]] == ["factory-codex-a", "factory-codex-c"]

    assert cleanup_script.main(["--db-path", str(db_path), "--json", "--delete"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["dry_run"] is False
    assert sorted(deleted) == ["factory-codex-a", "factory-codex-c"]
    assert [item["volume"] for item in report["deleted"]] == ["factory-codex-a", "factory-codex-c"]
    assert "t3code-usage-v2" not in [item["volume"] for item in report["targets"]]


def test_legacy_modules_routes_keys_and_import_control_are_removed(qa_app_client):
    assert importlib.util.find_spec("sandbox.sign_in_volumes") is None
    assert importlib.util.find_spec("sandbox.host_config._pool_prefix") is None
    assert importlib.util.find_spec("sandbox.host_config._pools") is None
    import sandbox.host_config as host_config
    from sandbox.host_config import REGISTRY

    names = {key.name for key in REGISTRY.keys}
    assert not names & {"codex_pool_prefix", "claude_pool_prefix"}
    assert not hasattr(host_config, "pool_prefix")

    client = qa_app_client
    assert client.post("/api/sign-in-accounts/import-modal-volumes").status_code == 404
    assert client.get("/api/sign-ins/sandbox/status").status_code == 404
    assert client.put("/api/host-config/codex_pool_prefix", json={"value": "x"}).status_code == 404
    assert client.put("/api/host-config/claude_pool_prefix", json={"value": "x"}).status_code == 404
    provider_sources = Path(__file__).resolve().parents[3] / "dashboard/apps/web/components/sign-ins"
    assert (provider_sources / "provider-accounts-panel.tsx").is_file()
    assert not (provider_sources / "modal-import-control.tsx").exists()


@pytest.fixture
def qa_app_client(monkeypatch):
    from sandbox.web import create_app

    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        yield client
