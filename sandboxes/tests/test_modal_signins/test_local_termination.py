"""Local CLI controlled termination settles the Factory Backend-owned leases and save-back state."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import modal
import pytest

from sandbox.apps._features import SandboxFeatures
from sandbox.apps._store import set_default_store
from sandbox.launch_options import SandboxLaunchConfiguration
from sandbox.modal_signins import ModalSignInsService
from sandbox.modal_signins._providers import FILE_SCRIPT
from modal_signins_support import FakeSandbox, Harness

pytestmark = pytest.mark.slow_sandbox

ROTATED = b'{"tokens":{"access_token":"rotated","refresh_token":"rotated-r"}}'
CONFIG = SandboxLaunchConfiguration(
    vm=False, memory=None, modal=False, sops=False, react_native=False, metro_port=8081,
    no_cloudflare=False, xfce=False, xfce_port=3000, xfce_password=None, testing=False,
    repo=None, github_branch=None,
)


def _snapshot_ready(sandbox):
    sandbox.snapshot_filesystem = MagicMock(return_value=MagicMock(object_id="im-snap"))
    original = FakeSandbox.exec

    def exec_side_effect(*args, **kwargs):
        if len(args) > 2 and args[2] == FILE_SCRIPT:
            return original(sandbox, *args, **kwargs)
        process = MagicMock()
        process.wait.return_value = 0 if args and args[0] == "sync" else 1
        process.stdout.read.return_value = ""
        process.stderr.read.return_value = ""
        return process

    sandbox.exec = exec_side_effect
    return sandbox


def _setup(tmp_path, monkeypatch, *, sandbox_id="sb-object", unreadable=False, unconfirmed=False,
           missing=False, split_handles=False):
    host_dir, local_dir = tmp_path / "host", tmp_path / "local"
    host_dir.mkdir()
    local_dir.mkdir()
    host = Harness(host_dir)
    local = Harness(local_dir)
    sign_in_id = host.sign_in("codex", "a@example.test")
    lease = host.lease("codex", sign_in_id, ref=sandbox_id)
    sandbox = _snapshot_ready(FakeSandbox(sandbox_id))
    backend_sandbox = _snapshot_ready(FakeSandbox(sandbox_id)) if split_handles else sandbox
    backend_sandbox.files["/root/.codex-profile/auth.json"] = (ROTATED, 0o600)
    if unreadable:
        backend_sandbox.read_errors.add("/root/.codex-profile/auth.json")
    if unconfirmed:
        backend_sandbox.unconfirmed = True

    def sandbox_factory(requested_id, *, client):
        if missing:
            raise modal.exception.NotFoundError("gone")
        return backend_sandbox

    service = ModalSignInsService(
        signs=host.signs, store=host.store,
        client_factory=lambda profile: f"client-{profile}",
        sandbox_factory=sandbox_factory,
    )
    calls = []

    class Backend:
        def __init__(self, config):
            self.config = config

        def terminate(self, body):
            calls.append(body)
            return service.terminate(body)

    monkeypatch.setattr("sandbox.modal_signins._settlement.FactoryBackendTransport", Backend)
    monkeypatch.setattr("sandbox.config.resolve_factory_credentials", lambda **kwargs: SimpleNamespace(extra_env={}))
    monkeypatch.setenv("MODAL_SANDBOX_ENDPOINT_URL", "https://factory.example.test")
    monkeypatch.setenv("WEB_UI_USERNAME", "u")
    monkeypatch.setenv("WEB_UI_PASSWORD", "p")
    set_default_store(local.store)
    local.store.record_sandbox_features(SandboxFeatures(
        sandbox_id=sandbox_id, sandbox_name=sandbox_id, launch_config=CONFIG,
    ))
    monkeypatch.setattr("sandbox.profiles.get_active_profile_name", lambda config_path=None: "work")
    monkeypatch.setattr("sandbox.profiles.has_own_client", lambda name: True)
    monkeypatch.setattr("sandbox.profiles.get_client_for_profile", lambda profile=None, **kwargs: MagicMock())
    monkeypatch.setattr("modal.Sandbox.from_id", lambda requested_id, client=None: sandbox)
    monkeypatch.setattr("sandbox.snapshots.record_snapshot", lambda **kwargs: {"name": "snap"})
    monkeypatch.setattr("sandbox.t3_connect.cleanup_managed_sandbox", lambda requested_id: None)
    monkeypatch.setattr("sandbox.github_app._modal.revoke_modal_access", lambda requested_id: None)
    monkeypatch.setattr("sandbox.lifecycle.lookup_sandbox", lambda requested_id, profile=None: (sandbox, "work", None))
    monkeypatch.setattr("sandbox.lifecycle.clear_sandbox_metadata_cache", lambda requested_id: None)
    return host, local, sandbox, lease, calls


def test_cli_snapshot_terminate_delegates_to_backend_and_releases_the_host_lease(tmp_path, monkeypatch):
    host, local, sandbox, lease, calls = _setup(tmp_path, monkeypatch)

    from sandbox.cli import capture_snapshot

    image_id = capture_snapshot("sb-object", terminate=True)

    assert image_id == "im-snap"
    assert calls == [{"sandbox_id": "sb-object", "modal_profile": "work"}]
    assert sandbox.terminate_calls == [True]
    assert host.lease_rows() == 0
    fresh = host.lease("codex", None, label="check", ref="check")
    assert fresh.files["auth.json"] == ROTATED
    fresh.release()
    _ = local, lease


def test_manage_sandboxes_terminate_delegates_to_backend_and_releases_the_host_lease(tmp_path, monkeypatch):
    host, local, sandbox, lease, calls = _setup(tmp_path, monkeypatch)

    from scripts.manage_sandboxes import terminate_sandboxes

    results = terminate_sandboxes(["sb-object"])

    assert results == [{"id": "sb-object", "status": "terminated", "exit_code": 0,
                        "profile": "work", "providers": {"saved": ["codex"], "held": []}}]
    assert calls == [{"sandbox_id": "sb-object", "modal_profile": "work"}]
    assert sandbox.terminate_calls == [True]
    assert host.lease_rows() == 0
    fresh = host.lease("codex", None, label="check", ref="check")
    assert fresh.files["auth.json"] == ROTATED
    fresh.release()
    _ = local, lease


@pytest.mark.parametrize("path", ["snapshot", "manage"])
@pytest.mark.parametrize("failure", ["unreadable", "unsaved", "unconfirmed", "missing"])
def test_local_controlled_termination_holds_backend_leases_on_doubt(tmp_path, monkeypatch, path, failure):
    host, local, sandbox, lease, calls = _setup(
        tmp_path, monkeypatch,
        unreadable=failure == "unreadable", unconfirmed=failure == "unconfirmed",
        missing=failure == "missing",
    )
    if failure == "unsaved":
        monkeypatch.setattr("sandbox.sign_ins._lease.Lease.save", MagicMock(side_effect=RuntimeError("save failed")))

    if path == "snapshot":
        from sandbox.cli import capture_snapshot

        if failure in {"unreadable", "unsaved"}:
            assert capture_snapshot("sb-object", terminate=True) == "im-snap"
        else:
            expected = "did not confirm" if failure == "unconfirmed" else "could not be found"
            with pytest.raises(RuntimeError, match=expected):
                capture_snapshot("sb-object", terminate=True)
    else:
        from scripts.manage_sandboxes import terminate_sandboxes

        result = terminate_sandboxes(["sb-object"])[0]
        if failure in {"unreadable", "unsaved"}:
            assert result["status"] == "terminated"
            assert result["providers"] == {"saved": [], "held": ["codex"]}
        else:
            expected = "did not confirm" if failure == "unconfirmed" else "could not be found"
            assert result["status"] == "error"
            assert expected in result["error"]

    assert calls == [{"sandbox_id": "sb-object", "modal_profile": "work"}]
    assert sandbox.terminate_calls == ([] if failure == "missing" else [True])
    assert host.lease_rows() == 1
    sign_in = next(iter(host.signs.accounts("codex")))
    assert sign_in["sign_ins"][0]["state"] == "unknown"
    _ = local, lease


@pytest.mark.parametrize("path", ["snapshot", "manage"])
def test_local_termination_does_not_report_success_while_the_local_handle_is_running(tmp_path, monkeypatch, path):
    host, local, sandbox, lease, calls = _setup(tmp_path, monkeypatch, split_handles=True)

    if path == "snapshot":
        from sandbox.cli import capture_snapshot

        with pytest.raises(RuntimeError, match="still running"):
            capture_snapshot("sb-object", terminate=True)
    else:
        from scripts.manage_sandboxes import terminate_sandboxes

        result = terminate_sandboxes(["sb-object"])[0]
        assert result["status"] == "error"
        assert "still running" in result["error"]

    assert calls == [{"sandbox_id": "sb-object", "modal_profile": "work"}]
    assert sandbox.terminate_calls == []
    assert sandbox.poll() is None
    assert host.lease_rows() == 0  # the backend settled its own handle; the CLI still reports failure
    _ = local, lease
