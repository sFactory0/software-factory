"""The Modal launcher sends the secret-free Provider Plan the shared startup interpreter applies."""

import base64
import json
import unittest
from unittest.mock import MagicMock, patch

from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher


class TestModalProviderPlan(unittest.TestCase):
    @patch("modal.Sandbox.create")
    @patch("modal.App.lookup")
    def test_launcher_sends_a_secret_free_provider_plan(self, mock_lookup, mock_create):
        mock_sandbox = MagicMock()
        mock_sandbox.object_id = "sb-provider-plan"
        mock_sandbox.poll.return_value = None
        mock_sandbox.tunnels.return_value = {}
        mock_create.return_value = mock_sandbox

        launcher = SandboxLauncher(
            build_image_fn=MagicMock(),
            load_pubkey_fn=MagicMock(return_value="key"),
        )
        launcher.launch(LaunchRequest(name="provider-plan-app"))

        plan = json.loads(base64.b64decode(mock_create.call_args.kwargs["env"]["FACTORY_PROVIDER_PLAN_B64"]))
        self.assertEqual(plan, {
            "home": "/root",
            "t3_base": "/root/.t3",
            "opencode_env": "/root/.config/opencode/opencode.env",
            "t3_defaults_path": "/run/factory/t3-defaults.json",
        })
        self.assertNotIn("OPENCODE_GO_API_KEY", plan)
        self.assertNotIn("ANTIGRAVITY_TOKENS", plan)
