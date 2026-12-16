"""Launcher bare-repository error guidance on a Factory Host versus a local CLI."""

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher


@patch("modal.Sandbox.create")
@patch("modal.App.lookup")
def test_launcher_bare_repo_without_connection_on_host_names_the_connection(mock_lookup, mock_create):
    launcher = SandboxLauncher(
        build_image_fn=MagicMock(),
        load_pubkey_fn=MagicMock(return_value="key"),
        repo_root=Path("/nonexistent"),
    )
    with (
        patch.dict(os.environ, {"GH_ORG_NAME": "ignored"}, clear=False),
        patch("sandbox.host_config.on_factory_host", return_value=True),
        patch("sandbox.host_config.github_org", return_value=None),
    ):
        with pytest.raises(ValueError) as caught:
            launcher.launch(LaunchRequest(repo="bare-repo"))
    message = str(caught.value)
    assert "connect a GitHub Organization in Factory Settings → Connections" in message
    assert "GH_ORG_NAME" not in message
