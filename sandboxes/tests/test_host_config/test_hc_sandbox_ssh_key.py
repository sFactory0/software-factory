"""Factory-managed sandbox SSH key generation, rotation, and host-side SSH helper."""

from __future__ import annotations

import json
from pathlib import Path
import stat
import subprocess

import pytest
from fastapi.testclient import TestClient

from host_config_support import ED25519, reopen
from sandbox.apps._store import set_default_store
from sandbox.host_config import (
    HostConfig,
    _sandbox_ssh_key as key_state,
    ensure_sandbox_ssh_key,
    sandbox_ssh_key_status,
    stored_sandbox_ssh_private_key,
)
from sandbox.sandbox_ssh_cli import main as sandbox_ssh_main, run_sandbox_ssh
from sandbox.ssh_local_key import load_ssh_pub_key
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox

URL = "/api/host-config"


def test_startup_generates_an_initial_pair_without_returning_the_private_key(config):
    public = ensure_sandbox_ssh_key(config)
    private = stored_sandbox_ssh_private_key(config)
    assert public and private
    assert public == key_state.public_key_from_private(private)
    assert public.startswith("ssh-ed25519 ")
    status = sandbox_ssh_key_status(config)
    assert status == {"state": "managed", "public_key": public, "fingerprint": key_state.public_key_fingerprint(public)}
    view = config.view("ssh_public_key")
    assert view["configured"] is True and view["value"] == public and view["managed"] is True
    assert view["exportable"] is False and view["fingerprint"] == status["fingerprint"]
    assert "sandbox_ssh_private_key" not in json.dumps(view)
    assert private not in json.dumps(config.view_all())
    # Idempotent: a restart keeps the same key pair.
    assert ensure_sandbox_ssh_key(reopen(config)) == public
    assert stored_sandbox_ssh_private_key(reopen(config)) == private


def test_legacy_public_key_is_kept_and_not_treated_as_generated(config, monkeypatch):
    # Simulate a pre-upgrade saved public key with no stored private key.
    from sandbox.host_config import _state
    SETTINGS_RECORD = _state.SETTINGS_RECORD

    with config.store._tx() as conn:
        settings = config.store._db_get_singleton(conn, SETTINGS_RECORD, _state.Record) or _state.Record()
        settings.entries["ssh_public_key"] = _state.Entry(value=ED25519)
        settings.seeded.append("ssh_public_key")
        config.store._db_put_singleton(conn, SETTINGS_RECORD, settings)

    assert ensure_sandbox_ssh_key(config) is None
    assert config.resolve("ssh_public_key") == ED25519
    assert stored_sandbox_ssh_private_key(config) is None
    assert sandbox_ssh_key_status(config)["state"] == "legacy"


def test_rotation_replaces_both_parts_and_returns_the_private_key_once(config):
    first_public = ensure_sandbox_ssh_key(config)
    first_private = stored_sandbox_ssh_private_key(config)
    rotated = config.rotate_sandbox_ssh_key()
    second_private = stored_sandbox_ssh_private_key(config)
    second_public = config.resolve("ssh_public_key")
    assert rotated["private_key"] == second_private and rotated["private_key"] != first_private
    assert second_public != first_public and rotated["item"]["value"] == second_public
    assert rotated["item"]["fingerprint"] == key_state.public_key_fingerprint(second_public)
    assert second_public == key_state.public_key_from_private(second_private)
    assert "sandbox_ssh_private_key" not in json.dumps(config.view_all())
    assert second_private not in json.dumps(config.view_all())


@pytest.fixture
def client(config, monkeypatch):
    set_default_store(config.store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        client.config = config
        yield client
    set_default_store(None)


def test_rotation_route_returns_no_store_private_key_once_and_never_in_generic_views(client, caplog):
    caplog.set_level("DEBUG")
    response = client.post(f"{URL}/ssh-key/rotate")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    private = body["private_key"]
    assert private.startswith("-----BEGIN OPENSSH PRIVATE KEY-----\n")
    assert body["item"]["value"] == key_state.public_key_from_private(private)
    assert private not in json.dumps(client.get(URL).json())
    assert client.put(f"{URL}/ssh_public_key", json={"value": ED25519}).status_code == 404
    assert client.delete(f"{URL}/ssh_public_key").status_code == 404
    assert private not in caplog.text


def test_host_helper_materializes_a_temporary_private_key_and_deletes_it(config, monkeypatch):
    public = ensure_sandbox_ssh_key(config)
    private = stored_sandbox_ssh_private_key(config)
    seen: dict = {}

    def fake_run(argv, **kwargs):
        assert private not in " ".join(argv) and public not in " ".join(argv)
        key_path = Path(argv[argv.index("-i") + 1])
        seen["mode"] = stat.S_IMODE(key_path.stat().st_mode)
        seen["content"] = key_path.read_text()
        seen["argv"] = argv
        seen["kwargs"] = kwargs
        return subprocess.CompletedProcess(argv, 0, "inside\n", "")

    monkeypatch.setattr("sandbox.sandbox_ssh_cli.subprocess.run", fake_run)
    result = run_sandbox_ssh(
        "sandbox.modal.example", 32000, ["check-sf", "--context"], user="root", timeout=30, config=config
    )
    assert result.returncode == 0 and result.stdout == "inside\n"
    assert seen["mode"] == 0o600 and seen["content"] == private
    assert not Path(seen["argv"][seen["argv"].index("-i") + 1]).exists()
    assert seen["argv"][-1] == "check-sf --context"
    assert seen["argv"][-2] == "root@sandbox.modal.example"
    assert seen["argv"][-4:-2] == ["-p", "32000"]


def test_host_helper_check_json_never_prints_the_private_key(config, monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("ADMIN_SANDBOX", raising=False)
    missing_path = tmp_path / "missing.db"
    monkeypatch.setenv("FACTORY_STATE_DB_PATH", str(missing_path))
    assert sandbox_ssh_main(["--check", "--allow-missing"]) == 0
    missing = capsys.readouterr().out
    assert json.loads(missing)["state"] == "missing" and "PRIVATE KEY" not in missing
    assert not missing_path.exists()  # --check is read-only and never creates a database
    monkeypatch.setenv("FACTORY_STATE_DB_PATH", str(config.store.db_path))
    ensure_sandbox_ssh_key(config)
    private = stored_sandbox_ssh_private_key(config)
    assert private not in capsys.readouterr().out
    assert sandbox_ssh_main(["--check"]) == 0
    managed = capsys.readouterr().out
    status = json.loads(managed)
    assert status["state"] == "managed" and status["fingerprint"].startswith("SHA256:")
    assert private not in managed and "PRIVATE KEY" not in managed
    assert sandbox_ssh_main(["--check", "--allow-missing"]) == 0


def test_a_corrupt_stored_private_key_is_reported_missing_and_repaired_on_startup(config):
    from sandbox.host_config import _state

    with config.store._tx() as conn:
        credentials = config.store._db_get_singleton(conn, _state.CREDENTIALS_RECORD, _state.Record) or _state.Record()
        credentials.entries["sandbox_ssh_private_key"] = _state.Entry(value="not a private key")
        credentials.seeded.append("sandbox_ssh_private_key")
        config.store._db_put_singleton(conn, _state.CREDENTIALS_RECORD, credentials)

    assert sandbox_ssh_key_status(config)["state"] == "missing"
    assert config.rotate_sandbox_ssh_key()["private_key"].startswith("-----BEGIN OPENSSH PRIVATE KEY-----")
    with config.store._tx() as conn:
        credentials = config.store._db_get_singleton(conn, _state.CREDENTIALS_RECORD, _state.Record)
        credentials.entries["sandbox_ssh_private_key"] = _state.Entry(value="not a private key")
        config.store._db_put_singleton(conn, _state.CREDENTIALS_RECORD, credentials)
    assert ensure_sandbox_ssh_key(config) == key_state.public_key_from_private(stored_sandbox_ssh_private_key(config))
    assert sandbox_ssh_key_status(config)["state"] == "managed"


def test_admin_sandbox_dispatches_the_helper_over_the_strict_factory_host_connection(monkeypatch, tmp_path):
    import subprocess

    monkeypatch.setenv("ADMIN_SANDBOX", "1")
    monkeypatch.setenv("FACTORY_HOST_SSH_HOST", "factory.example.com")
    monkeypatch.setenv("FACTORY_HOST_SSH_PRIVATE_KEY", "synthetic-key")
    monkeypatch.delenv("FACTORY_STATE_DB_PATH", raising=False)
    monkeypatch.delenv("FACTORY_DATA_DIR", raising=False)
    monkeypatch.delenv("FACTORY_STATE_DIR", raising=False)
    captured: dict = {}

    def fake_remote(payload, timeout):
        captured.update(payload=payload, timeout=timeout)
        return subprocess.CompletedProcess([], 0, json.dumps({"state": "managed", "public_key": "k", "fingerprint": "SHA256:x"}) + "\n", "")

    monkeypatch.setattr("sandbox.sandbox_ssh_cli._call_remote", fake_remote)
    assert sandbox_ssh_main(["--check"]) == 0
    assert captured["payload"]["action"] == "check"
    assert captured["payload"]["db_path"] == "/opt/sandbox-dashboard/.data/factory.db"


def test_host_helper_refuses_missing_key_without_creating_one(config):
    with pytest.raises(RuntimeError, match="No generated sandbox SSH key"):
        run_sandbox_ssh("host", 22, ["true"], config=config)
    assert stored_sandbox_ssh_private_key(config) is None


def test_direct_cli_key_source_uses_explicit_env_or_local_pubkey_and_has_no_repo_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("SSH_AUTHORIZED_KEY", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(ValueError, match="SSH_AUTHORIZED_KEY"):
        load_ssh_pub_key()
    monkeypatch.setenv("SSH_AUTHORIZED_KEY", ED25519)
    assert load_ssh_pub_key() == ED25519
    monkeypatch.delenv("SSH_AUTHORIZED_KEY")
    pub = tmp_path / ".ssh" / "modal-sandbox.pub"
    pub.parent.mkdir()
    pub.write_text(ED25519 + "\n")
    assert load_ssh_pub_key() == ED25519


def test_backend_start_generates_the_initial_host_managed_key(tmp_path, monkeypatch):
    import sandbox.server as server

    monkeypatch.setenv("FACTORY_INSTANCE_ROLE", "staging")
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(server, "seed_modal_environment_from_tokens", lambda: None)
    monkeypatch.setattr(server, "recover_interrupted_logins", lambda store: None)
    monkeypatch.setattr(server, "set_launch_dispatcher", lambda dispatch: None)
    monkeypatch.setattr(server, "set_refresh_dispatcher", lambda dispatch: None)
    set_default_store(None)
    try:
        store = server.configure_host_backend(db_path=tmp_path / "factory.db")
        status = sandbox_ssh_key_status(HostConfig(store=store))
        assert status["state"] == "managed" and status["public_key"]
    finally:
        set_default_store(None)
