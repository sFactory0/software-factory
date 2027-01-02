"""Modal launches deliver the Factory Host connection and admin marker only to Admin Sandboxes (ADR 0220)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from sandbox.apps._store import set_default_store
from sandbox.core import LaunchRequest
from sandbox.host_config import ensure_sandbox_ssh_key
from sandbox.host_config._factory_host import Connection, HostKey
from sandbox.launcher import SandboxLauncher

pytestmark = pytest.mark.slow_sandbox


def test_modal_admin_launch_declares_factory_host_access_and_non_admin_does_not(config, tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("modal.Image.from_id", MagicMock())
    monkeypatch.setattr("sandbox.launcher.issue_modal_access", lambda *args, **kwargs: {})
    monkeypatch.setattr("sandbox.launcher.mint_launch_usage_env", lambda *args, **kwargs: {})
    connection = Connection(
        host="factory.example.com", user="root", port=22, private_key="key-material",
        keys=[HostKey(key_type="ssh-ed25519", public_key="AAAA", fingerprint="SHA256:abc")],
    )
    monkeypatch.setattr("sandbox.host_config._factory_host.load", lambda config=None: connection)
    set_default_store(config.store)
    ensure_sandbox_ssh_key(config)
    try:
        launcher = SandboxLauncher(
            repo_root=tmp_path, build_image_fn=MagicMock(), resolve_provenance_fn=lambda _: {},
            resolve_git_identity_fn=lambda: {},
        )
        for admin, expected_access, expected_marker in (
            (True, "available", "1"), (False, "none", None),
        ):
            captured: dict = {}

            def stop_create(*_args, **kwargs):
                captured.update(kwargs)
                raise RuntimeError("stop after environment assembly")

            monkeypatch.setattr("modal.Sandbox.create", stop_create)
            with pytest.raises(RuntimeError, match="stop after environment assembly"):
                launcher.launch(LaunchRequest(
                    name="box", repo="example-org/software-factory" if not admin else "example-org/other", admin=admin,
                ))
            env = captured["env"]
            assert env["WORKSTATION_ACCESS_FACTORY_HOST"] == expected_access
            assert env.get("ADMIN_SANDBOX") == expected_marker
            delivered = {key: value for secret in captured["secrets"] for key, value in secret.items()}
            assert ("FACTORY_HOST_SSH_PRIVATE_KEY" in delivered) is admin
            assert ("FACTORY_HOST_KNOWN_HOSTS" in delivered) is admin
    finally:
        set_default_store(None)
