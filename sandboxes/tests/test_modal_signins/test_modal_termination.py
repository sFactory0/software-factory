"""Controlled Modal termination reads credentials back before stop and holds the lease on doubt (ADR 0214)."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import modal
import pytest

from sandbox.apps._store import set_default_store
from sandbox.launch_options import SandboxLaunchConfiguration
from sandbox.modal_signins import confirm_removed, settle_sandbox
from modal_signins_support import FakeSandbox, Harness

pytestmark = pytest.mark.slow_sandbox

ROTATED = b'{"tokens":{"access_token":"rotated","refresh_token":"rotated-r"}}'


def _bind_lease(h, provider="codex", ref="sb-term", identity="a@example.test"):
    sign_in_id = h.sign_in(provider, identity)
    lease = h.lease(provider, sign_in_id, ref=ref)
    return sign_in_id, lease


def test_a_confirmed_termination_saves_the_latest_file_then_terminates_then_releases(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    sign_in_id, lease = _bind_lease(h)
    sandbox = FakeSandbox("sb-term")
    sandbox.files["/root/.codex-profile/auth.json"] = (ROTATED, 0o600)
    order = []
    from sandbox.modal_signins._providers import FILE_SCRIPT

    original_exec = sandbox.exec

    def exec_fn(*args, **kwargs):
        if len(args) > 4 and args[2] == FILE_SCRIPT and args[3] == "read":
            order.append("read")
        return original_exec(*args, **kwargs)

    sandbox.exec = exec_fn  # type: ignore[method-assign]
    original_terminate = sandbox.terminate

    def terminate(*, wait=False):
        order.append("terminate")
        return original_terminate(wait=wait)

    sandbox.terminate = terminate  # type: ignore[method-assign]
    from sandbox.sign_in_consumers import _removal

    original_release = _removal.release_all

    def release_all(leases):
        order.append("release")
        return original_release(leases)

    monkeypatch.setattr(_removal, "release_all", release_all)

    outcome = settle_sandbox(sandbox, [(0, h.signs.reattach(lease.token))], attempted=True)

    assert outcome == {"saved": ["codex"], "held": []}
    assert order == ["read", "terminate", "release"]
    assert sandbox.terminate_calls == [True]
    assert h.lease_rows() == 0
    fresh = h.lease("codex", None, label="check", ref="check")
    assert json.loads(fresh.files["auth.json"]) == json.loads(ROTATED)
    fresh.release()
    _ = sign_in_id


def test_an_unreadable_copy_holds_the_lease_and_still_terminates_the_sandbox(tmp_path):
    h = Harness(tmp_path)
    sign_in_id, lease = _bind_lease(h)
    sandbox = FakeSandbox("sb-term")
    sandbox.read_errors.add("/root/.codex-profile/auth.json")

    outcome = settle_sandbox(sandbox, [(0, lease)], attempted=True)

    assert outcome == {"saved": [], "held": ["codex"]}
    assert sandbox.terminate_calls == [True]
    assert h.signs.sign_in(sign_in_id)["state"] == "unknown"
    assert h.lease_rows() == 1


def test_an_unconfirmed_termination_holds_every_lease(tmp_path):
    h = Harness(tmp_path)
    codex, lease = _bind_lease(h, "codex", ref="sb-term")
    sandbox = FakeSandbox("sb-term")
    sandbox.files["/root/.codex-profile/auth.json"] = (ROTATED, 0o600)
    sandbox.unconfirmed = True

    with pytest.raises(RuntimeError, match="did not confirm"):
        settle_sandbox(sandbox, [(0, lease)], attempted=True)

    assert h.signs.sign_in(codex)["state"] == "unknown"
    assert h.lease_rows() == 1
    assert sandbox.terminate_calls == [True]


def test_a_missing_sandbox_from_poll_is_confirmed_absent():
    sandbox = FakeSandbox()
    sandbox.poll_code = modal.exception.NotFoundError("gone")
    # terminate returns normally, then poll raises NotFoundError: confirmed absent.
    confirm_removed(sandbox)
    assert sandbox.terminate_calls == [True]


def test_an_unexpected_poll_error_is_unconfirmed():
    sandbox = FakeSandbox()
    sandbox.poll_code = RuntimeError("network down")
    with pytest.raises(RuntimeError, match="could not confirm"):
        confirm_removed(sandbox)


def test_lifecycle_terminate_saves_back_through_the_default_store(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    set_default_store(h.store)
    sign_in_id, lease = _bind_lease(h, ref="sb-term")
    sandbox = FakeSandbox("sb-term")
    sandbox.files["/root/.codex-profile/auth.json"] = (ROTATED, 0o600)
    monkeypatch.setattr(
        "sandbox.lifecycle.lookup_sandbox", lambda sandbox_id, profile=None: (sandbox, "work", None)
    )
    monkeypatch.setattr("sandbox.t3_connect.cleanup_managed_sandbox", lambda sandbox_id: None)
    monkeypatch.setattr("sandbox.lifecycle.clear_sandbox_metadata_cache", lambda sandbox_id: None)

    from sandbox.lifecycle import terminate_sandbox

    result = terminate_sandbox("sb-term", profile="work")

    assert result["status"] == "terminated"
    assert result["providers"] == {"saved": ["codex"], "held": []}
    assert sandbox.terminate_calls == [True]
    assert h.lease_rows() == 0
    fresh = h.lease("codex", None, label="check", ref="check")
    assert fresh.files["auth.json"] == ROTATED
    fresh.release()


def test_snapshot_terminate_saves_back_before_stopping_and_releases_after(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    set_default_store(h.store)
    sign_in_id, lease = _bind_lease(h, ref="sb-snap")
    sandbox = FakeSandbox("sb-snap")
    sandbox.snapshot_filesystem = MagicMock(return_value=MagicMock(object_id="im-snap"))
    sandbox.files["/root/.codex-profile/auth.json"] = (ROTATED, 0o600)
    from sandbox.modal_signins._providers import FILE_SCRIPT

    def exec_side_effect(*args, **kwargs):
        if len(args) > 2 and args[2] == FILE_SCRIPT:
            return FakeSandbox.exec(sandbox, *args, **kwargs)
        process = MagicMock()
        process.wait.return_value = 0 if args and args[0] == "sync" else 1
        process.stdout.read.return_value = ""
        process.stderr.read.return_value = ""
        return process

    sandbox.exec = exec_side_effect
    config = SandboxLaunchConfiguration(
        vm=False, memory=None, modal=False, sops=False, react_native=False, metro_port=8081,
        no_cloudflare=False, xfce=False, xfce_port=3000, xfce_password=None, testing=False,
        repo=None, github_branch=None,
    )
    monkeypatch.setattr("sandbox.snapshots._require_sandbox_launch_config", lambda *args, **kwargs: config)
    monkeypatch.setattr("sandbox.snapshots.record_snapshot", lambda **kwargs: {"name": "snap"})
    monkeypatch.setattr("modal.Sandbox.from_id", lambda sandbox_id, client=None: sandbox)
    monkeypatch.setattr("sandbox.profiles.get_active_profile_name", lambda: "work")
    monkeypatch.setattr("sandbox.profiles.get_client_for_profile", lambda profile=None: MagicMock())
    monkeypatch.setattr("sandbox.profiles.has_own_client", lambda profile: True)
    monkeypatch.setattr("sandbox.t3_connect.cleanup_managed_sandbox", lambda sandbox_id: None)
    monkeypatch.setattr("sandbox.github_app._modal.revoke_modal_access", lambda sandbox_id: None)

    from sandbox.snapshots import capture_sandbox_snapshot

    result = capture_sandbox_snapshot("sb-snap", terminate=True, launch_config=config, echo=False)

    assert result.terminated is True
    assert sandbox.terminate_calls == [True]
    assert h.lease_rows() == 0
    fresh = h.lease("codex", None, label="check", ref="check")
    assert fresh.files["auth.json"] == ROTATED
    fresh.release()
