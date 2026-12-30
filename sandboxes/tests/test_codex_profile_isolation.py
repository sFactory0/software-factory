"""Launch tests must never reserve profiles in a configured Modal workspace."""

from unittest.mock import MagicMock, patch

import pytest

from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher


@pytest.mark.parametrize("provider", ["codex", "claude"])
def test_launch_tests_cannot_reserve_a_configured_provider_profile(tmp_path, monkeypatch, provider):
    prefix_key = f"{provider.upper()}_PROFILE_VOLUME_PREFIX"
    (tmp_path / ".env").write_text(f"{prefix_key}=operator-pool\n")
    monkeypatch.setenv(prefix_key, "operator-pool")
    sandbox = MagicMock()
    sandbox.object_id = "sb-unit-test"
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    launcher = SandboxLauncher(
        repo_root=tmp_path,
        build_image_fn=MagicMock(),
        load_pubkey_fn=lambda: "ssh-ed25519 fixture",
        resolve_git_identity_fn=lambda: {},
        resolve_provenance_fn=lambda root: {},
    )
    with (
        patch("modal.App.lookup"),
        patch("modal.Sandbox.create", return_value=sandbox),
        patch("sandbox.lifecycle.record_sandbox_connection_info"),
        patch("sandbox.modal_signins._launch.FactoryBackendTransport", side_effect=AssertionError(
            "Unit test attempted to reserve an operator profile"
        )) as reserve,
    ):
        running = launcher.launch(LaunchRequest(name="fixture"))

    reserve.assert_not_called()
    assert running.response.sign_ins == []
    assert running.response.providers == {}
