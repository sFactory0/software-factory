"""Modal Development Sandboxes use the one-repository Launch Capability and never receive a broad GH_TOKEN."""

from __future__ import annotations

import pytest

from sandbox.github_app import _modal
from sandbox.github_app._client import GitHubAppError, InstallationToken
from sandbox.github_app._store import GitHubLaunchStore
from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox._launcher_secrets import build_sandbox_secrets

pytestmark = pytest.mark.slow_sandbox


def test_modal_access_issues_a_capability_and_binds_the_modal_object_id(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    set_default_store(store)
    try:
        launch_store = GitHubLaunchStore(store.database)
        seen = []
        monkeypatch.setattr(_modal, "issue_for_launch", lambda repo, sandbox, **kw: seen.append((repo, sandbox, kw)) or {
            "FACTORY_GITHUB_TOKEN_URL": "https://factory.example/api/device-access/github-token",
            "FACTORY_GITHUB_CAPABILITY": "cap.secret",
        })
        env = _modal.issue_modal_access("acme/app", "app-1234")
        assert len(seen) == 1
        assert seen[0][:2] == ("acme/app", "app-1234")
        assert seen[0][2]["backend"] == "modal"
        assert env == {
            "FACTORY_GITHUB_TOKEN_URL": "https://factory.example/api/device-access/github-token",
            "FACTORY_GITHUB_CAPABILITY": "cap.secret",
        }
        credential_id, secret = launch_store.issue("acme/app", "app-1234", backend="modal")
        _modal.bind_modal_access("app-1234", "sb-modal-object")
        assert launch_store.for_sandbox("app-1234") == []
        assert [item.id for item in launch_store.for_sandbox("sb-modal-object")] == [credential_id]
        assert launch_store.authorize(credential_id, secret) is not None
    finally:
        set_default_store(None)


def test_modal_access_failure_is_a_clear_value_error_and_cleanup_logs_pending(monkeypatch):
    monkeypatch.setattr(_modal, "issue_for_launch", lambda *a, **kw: (_ for _ in ()).throw(GitHubAppError("Reconnect the GitHub App.", status=409)))
    with pytest.raises(ValueError, match="Reconnect the GitHub App"):
        _modal.issue_modal_access("acme/app", "app-1234")
    monkeypatch.setattr(_modal, "issue_for_launch", lambda *a, **kw: {})
    assert _modal.issue_modal_access("acme/app", "app-1234") == {}
    assert _modal.issue_modal_access(None, "app-1234") == {}
    monkeypatch.setattr(_modal, "revoke_launch", lambda sandbox_id: {"pending": 1, "error": "GitHub offline"})
    lines: list[str] = []
    _modal.revoke_modal_access("sb-1", lines.append)
    assert lines and "GitHub offline" in lines[0]


def test_guard_modal_access_revokes_on_launch_failure_and_not_on_success(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(_modal, "revoke_modal_access", lambda sandbox_id, log=None: calls.append(sandbox_id))

    class FakeLauncher:
        _modal_access_id = None

        @_modal.guard_modal_access
        def launch(self, req, register_ssh_config=False):
            self._modal_access_id = "app-1234"
            if req == "fail":
                raise RuntimeError("launch failed")
            self._modal_access_id = None
            return "ok"

    launcher = FakeLauncher()
    assert launcher.launch("ok") == "ok"
    assert calls == []
    with pytest.raises(RuntimeError, match="launch failed"):
        launcher.launch("fail")
    assert calls == ["app-1234"]


def test_modal_sandbox_secrets_carry_the_capability_and_never_a_broad_token(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    dotenv = tmp_path / ".env"
    dotenv.write_text("GH_TOKEN=ghp_broad_should_never_reach_sandbox\nGH_ORG_NAME=acme\n")
    secrets = build_sandbox_secrets(
        dotenv,
        target_repository_name="acme/app",
        launch_api_env={
            "FACTORY_GITHUB_TOKEN_URL": "https://factory.example/api/device-access/github-token",
            "FACTORY_GITHUB_CAPABILITY": "cred.secret",
        },
        host_config=True,
        modal_requested=False,
    )
    env = secrets.env
    assert env["FACTORY_GITHUB_TOKEN_URL"].endswith("/api/device-access/github-token")
    assert env["FACTORY_GITHUB_CAPABILITY"] == "cred.secret"
    assert "GH_TOKEN" not in env and "GITHUB_TOKEN" not in env and "GH_ORG_NAME" not in env
