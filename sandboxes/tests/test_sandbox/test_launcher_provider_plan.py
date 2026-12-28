"""The Modal launcher sends the secret-free Provider Plan the shared startup interpreter applies."""

import base64
import json
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
import pytest

pytestmark = pytest.mark.slow_sandbox


def _claims(instance_plan=None, report=None):
    """Working copies of a launch that holds the given extra-account plan and lease report (ADR 0214)."""
    @contextmanager
    def working_copies(*args, **kwargs):
        yield SimpleNamespace(
            secrets=[], bind=lambda sandbox_id: None, label=lambda provider: None,
            instance_plan=lambda: instance_plan or {}, report=lambda: list(report or []),
        )
    return working_copies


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
            # Providers with no extra account plan nothing extra: an empty list adds no accounts key.
            working_copies_fn=_claims(instance_plan={"codex": [], "claude": [], "opencode": [], "antigravity": []}),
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

    @patch("modal.Sandbox.create")
    @patch("modal.App.lookup")
    def test_launcher_names_each_extra_account_in_the_plan_and_reports_every_lease(self, mock_lookup, mock_create):
        mock_sandbox = MagicMock()
        mock_sandbox.object_id = "sb-accounts"
        mock_sandbox.poll.return_value = None
        mock_sandbox.tunnels.return_value = {}
        mock_create.return_value = mock_sandbox
        extra = [{"instance_id": "codex-work", "display_name": "Work", "home": "/root/.codex-profile-2"}]
        rows = [
            {"provider": "codex", "sign_in_id": "si-personal", "name": "Personal", "reason": None,
             "account_id": "ca-personal", "account_name": "Personal", "primary": True, "instance_id": "codex"},
            {"provider": "codex", "sign_in_id": "si-work", "name": "Work", "reason": None,
             "account_id": "ca-work", "account_name": "Work", "primary": False, "instance_id": "codex-work"},
        ]
        launcher = SandboxLauncher(
            build_image_fn=MagicMock(),
            load_pubkey_fn=MagicMock(return_value="key"),
            working_copies_fn=_claims(instance_plan={"codex": extra, "claude": []}, report=rows),
        )

        running = launcher.launch(LaunchRequest(name="provider-accounts-app"))

        plan = json.loads(base64.b64decode(mock_create.call_args.kwargs["env"]["FACTORY_PROVIDER_PLAN_B64"]))
        self.assertEqual(plan["accounts"], {"codex": extra})
        self.assertEqual(running.response.sign_ins, rows)
        for row in rows:  # the plan names instances and homes, never the Sign-ins it stands for
            self.assertNotIn(row["sign_in_id"], json.dumps(plan))
