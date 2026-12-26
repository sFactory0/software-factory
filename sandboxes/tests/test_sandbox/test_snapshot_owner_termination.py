"""Capture discovers the owning Modal Profile; termination needs the environment client to see it (ADR 0238)."""

import contextlib
import io
import unittest
from unittest.mock import MagicMock, patch

from sandbox.launch_options import SandboxLaunchConfiguration
from sandbox.snapshots import capture_sandbox_snapshot


def _launch_config() -> SandboxLaunchConfiguration:
    return SandboxLaunchConfiguration(
        vm=False, memory=None, modal=False, sops=False, react_native=False, metro_port=8081, no_cloudflare=False,
        xfce=False, xfce_port=3000, xfce_password=None, testing=False, repo=None, github_branch=None,
    )


def _sandbox(image_id: str) -> MagicMock:
    sandbox = MagicMock(name="sandbox")
    sandbox.exec.return_value.wait.return_value = 1
    sandbox.snapshot_filesystem.return_value.object_id = image_id
    return sandbox


def _visible_to(sandbox: MagicMock, clients: tuple):
    """Stands in for modal.Sandbox.from_id: listed clients resolve the sandbox; None is the environment client."""

    def from_id(sandbox_id, client=None):
        if client not in clients:
            raise LookupError(f"{sandbox_id} is not visible to this client")
        return sandbox

    return from_id


@patch("sandbox.snapshots.record_snapshot")
class TestCaptureOwnerTermination(unittest.TestCase):
    """Discovery names the owning profile. Termination goes ahead only when the environment client sees the sandbox."""

    def setUp(self):
        # Discovery and the termination cleanup must never reach real profiles, registry or GitHub App state.
        self.get_all_clients = self._start("sandbox.profiles.get_all_clients", return_value={})
        self.cleanup_managed = self._start("sandbox.t3_connect.cleanup_managed_sandbox")
        self.revoke_access = self._start("sandbox.github_app._modal.revoke_modal_access")

    def _start(self, target: str, **kwargs):
        patcher = patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def _capture(self, sandbox: MagicMock, visible: tuple, clients: dict, **kwargs):
        self.get_all_clients.return_value = clients
        with patch("modal.Sandbox.from_id", side_effect=_visible_to(sandbox, visible)), contextlib.redirect_stdout(
            io.StringIO()
        ) as out:
            result = capture_sandbox_snapshot("sb-owned", launch_config=_launch_config(), **kwargs)
        return result, out.getvalue()

    def test_capture_without_terminate_prints_and_records_the_owner_profile(self, mock_record):
        owner, sandbox = MagicMock(name="owner-client"), _sandbox("im-owned")
        clients = {"other": MagicMock(name="other-client"), "owner": owner}

        result, output = self._capture(sandbox, (owner,), clients, echo=True)

        self.assertEqual(result.image_id, "im-owned")
        self.assertEqual(mock_record.call_args.kwargs["profile"], "owner")
        self.assertIn("Modal profile 'owner'", output)
        sandbox.terminate.assert_not_called()

    def test_terminate_of_a_sandbox_owned_by_another_profile_is_refused_before_any_write(self, mock_record):
        for echo in (True, False):
            with self.subTest(echo=echo):
                owner, sandbox = MagicMock(name="owner-client"), _sandbox("im-never")
                clients = {"other": MagicMock(name="other-client"), "owner": owner}

                with self.assertRaises(ValueError) as refused:
                    self._capture(sandbox, (owner,), clients, terminate=True, echo=echo)

                message = str(refused.exception)
                self.assertIn("owned by Modal profile 'owner'", message)
                self.assertIn("Nothing was captured and nothing was terminated", message)
                self.assertIn("reserved to the operator (ADR 0238)", message)
                sandbox.exec.assert_not_called()
                sandbox.snapshot_filesystem.assert_not_called()
                sandbox.terminate.assert_not_called()
                mock_record.assert_not_called()
                self.cleanup_managed.assert_not_called()
                self.revoke_access.assert_not_called()

    def test_terminate_through_the_environment_client_is_unchanged_without_profiles(self, mock_record):
        sandbox = _sandbox("im-env")

        result, _ = self._capture(sandbox, (None,), {}, terminate=True)

        self.assertEqual(result.image_id, "im-env")
        self.assertTrue(result.terminated)
        self.assertIsNone(mock_record.call_args.kwargs["profile"])
        sandbox.terminate.assert_called_once()
        self.cleanup_managed.assert_called_once_with("sb-owned")
        self.revoke_access.assert_called_once_with("sb-owned")

    def test_terminate_through_the_default_fallback_client_is_unchanged(self, mock_record):
        # profiles.get_all_clients names the environment client "default" when no profile is configured.
        environment = MagicMock(name="environment-client")
        sandbox = _sandbox("im-default")

        result, _ = self._capture(sandbox, (None, environment), {"default": environment}, terminate=True)

        self.assertEqual(result.image_id, "im-default")
        sandbox.terminate.assert_called_once()
        self.cleanup_managed.assert_called_once_with("sb-owned")

    def test_terminate_proceeds_for_a_configured_profile_the_environment_client_also_sees(self, mock_record):
        # The active profile is usually the environment's own workspace: the guard must not refuse it.
        active = MagicMock(name="active-profile-client")
        sandbox = _sandbox("im-active")

        result, _ = self._capture(sandbox, (None, active), {"main": active}, terminate=True)

        self.assertEqual(result.image_id, "im-active")
        self.assertEqual(mock_record.call_args.kwargs["profile"], "main")
        sandbox.terminate.assert_called_once()
