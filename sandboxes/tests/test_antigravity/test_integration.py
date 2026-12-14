"""Authenticated routes, host/local launch boundaries, and stable runtime provisioning."""

import json
import os
from pathlib import Path
import subprocess

import pytest
from fastapi.testclient import TestClient

from sandbox.antigravity import _native
from sandbox.antigravity import _oauth
from sandbox.apps._store import set_default_store
from sandbox._launcher_secrets import build_sandbox_secrets
from sandbox.web import create_app


@pytest.fixture
def client(service, monkeypatch):
    set_default_store(service.store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as client:
        yield client
    set_default_store(None)


def test_management_routes_require_basic_auth_and_never_return_credentials(client, service, signed):
    account_id = signed()
    assert client.get("/api/antigravity-admin").status_code == 401
    client.auth = ("operator", "private-password")
    status = client.get("/api/antigravity-admin")
    assert status.status_code == 200
    assert status.headers["cache-control"] == "no-store"
    assert "private-refresh" not in status.text and "private-client" not in status.text
    assert client.post(f"/api/antigravity-admin/{account_id}/rename", json={"name": "Team"}).status_code == 200
    assert client.post(f"/api/antigravity-admin/{account_id}/primary").status_code == 200
    assert client.delete(f"/api/antigravity-admin/{account_id}").json() == {"removed": True}
    assert client.get("/api/antigravity-admin").json()["accounts"] == []
    assert client.post("/api/antigravity-admin/missing/login").status_code in {404, 409}


def test_host_overrides_old_dotenv_tokens_including_after_removal(service, signed, monkeypatch, tmp_path):
    account_id = signed()
    set_default_store(service.store)
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    dotenv = tmp_path / ".env"
    dotenv.write_text('ANTIGRAVITY_TOKENS=old-dotenv-token\nFACTORY_STATE_DB_PATH=private-host-path\n')
    try:
        data = build_sandbox_secrets(dotenv, host_antigravity=True).env
        account = json.loads(data["ANTIGRAVITY_TOKENS"])[0]
        assert account["instance_id"] == "antigravity"
        assert account["token"] == "private-refresh"
        assert "FACTORY_STATE_DB_PATH" not in data
        service.remove(account_id)
        logs = []
        assert build_sandbox_secrets(dotenv, host_antigravity=True, log_cb=logs.append).env["ANTIGRAVITY_TOKENS"] == "[]"
        assert "sign-in required" in logs[0]
        # Non-host/local and snapshot paths retain their existing configuration.
        assert build_sandbox_secrets(dotenv).env["ANTIGRAVITY_TOKENS"] == "old-dotenv-token"
        monkeypatch.delenv("FACTORY_BACKEND_LOCAL")
        assert build_sandbox_secrets(dotenv, host_antigravity=True).env["ANTIGRAVITY_TOKENS"] == "old-dotenv-token"
    finally:
        set_default_store(None)


def test_setup_retains_explicit_provider_id_and_per_account_oauth_binding(tmp_path):
    root = Path(__file__).resolve().parents[2]
    home = tmp_path / "home"
    home.mkdir()
    entries = [{"name": "Renamed account", "instance_id": "antigravity-retained", "token": "account-refresh",
                "client_id": "bound-client", "client_secret": "bound-secret"}]
    result = subprocess.run(["bash", str(root / "scripts/setup.sh"), "--t3"], capture_output=True, text=True, env={
        "PATH": os.environ["PATH"], "HOME": str(home), "FACTORY_WRITING_MODEL_DIR": str(root / "shared"),
        "ANTIGRAVITY_TOKENS": json.dumps(entries), "ANTIGRAVITY_CLIENT_ID": "wrong-global-client",
        "ANTIGRAVITY_CLIENT_SECRET": "wrong-global-secret",
    })
    assert result.returncode == 0, result.stderr
    settings = json.loads((home / ".t3/userdata/settings.json").read_text())
    assert settings["providerInstances"]["antigravity-retained"]["displayName"] == "Renamed account"
    auth = json.loads((home / ".gemini/antigravity-acp/acp_token.json").read_text())
    assert auth["client_id"] == "bound-client" and auth["client_secret"] == "bound-secret"
    assert auth["refresh_token"] == "account-refresh"


def test_host_writer_uses_saved_accounts_and_preserves_preference_after_rename(service, monkeypatch):
    from sandbox.quotas import _antigravity
    from sandbox.writing_model import _run
    monkeypatch.setenv("ANTIGRAVITY_TOKENS", '[{"name":"Primary","token":"first"},{"name":"Secondary","token":"second"}]')
    rows = service.accounts()
    service.set_primary(rows[1].id)
    service.rename(rows[1].id, "Renamed preferred account")
    monkeypatch.setenv("ANTIGRAVITY_TOKENS", '[{"name":"Do not use","token":"obsolete"}]')
    selected = []
    class Profile:
        def __init__(self, source):
            selected.append(source.instance_id)
        def generate(self, prompt, model=None, effort=None):
            return "draft"
    monkeypatch.setattr(_antigravity, "AntigravityProfile", Profile)
    assert _run._antigravity({}, "prompt", service.store) == "draft"
    assert selected == ["antigravity-secondary"]


def test_host_quota_labels_change_without_losing_cooldown_identity(service, signed):
    from sandbox.quotas import _antigravity
    account_id = signed()
    before = _antigravity.configured_profiles(service.store)[0]
    service.rename(account_id, "New label")
    after = _antigravity.configured_profiles(service.store)[0]
    assert before[0] == after[0]
    assert after[1].display_name == "New label"
