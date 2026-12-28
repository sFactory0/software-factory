"""Capture discovers the owning Modal Profile. The CLI and HTTP routes refuse cross-profile termination.

The CLI and the Dashboard/Factory Host routes (through `_outcomes.capture_snapshot`) pass
`refuse_owner_termination=True`; direct callers keep the default termination behavior (ADR 0238, #941).
"""

import base64
import contextlib
import io
import os
import unittest
from unittest.mock import MagicMock, call, patch

from fastapi.testclient import TestClient

from sandbox import _outcomes
from sandbox.cli import capture_snapshot as cli_capture_snapshot
from sandbox.launch_options import SandboxLaunchConfiguration
from sandbox.profiles import PROFILE_CREDENTIAL_LESS, PROFILE_OK, PROFILE_UNKNOWN, ProfileStatus
from sandbox.snapshots import SnapshotOwnerTerminationError, capture_sandbox_snapshot
from sandbox.web import app
import pytest

pytestmark = pytest.mark.slow_sandbox


def _launch_config() -> SandboxLaunchConfiguration:
    return SandboxLaunchConfiguration(
        vm=False, memory=None, modal=False, sops=False, react_native=False, metro_port=8081, no_cloudflare=False,
        xfce=False, xfce_port=3000, xfce_password=None, testing=False, repo=None, github_branch=None,
    )


def _sandbox(image_id: str) -> MagicMock:
    sandbox = MagicMock(name="sandbox")
    sandbox.running = True
    sandbox.terminate.side_effect = lambda: setattr(sandbox, "running", False)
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
    """Discovery names the owning profile. The CLI and HTTP routes refuse termination unless the environment client
    sees the sandbox.
    """

    def setUp(self):
        # Discovery and the termination cleanup must never reach real profiles, registry or GitHub App state.
        self.get_all_clients = self._start("sandbox.profiles.get_all_clients", return_value={})
        # The status seam answers from the same listing: a configured profile is listed under its own name, and the
        # environment fallback is listed as "default" only when no profile is configured.
        self.profile_status = self._start("sandbox.profiles.get_profile_status", side_effect=self._status)
        self.cleanup_managed = self._start("sandbox.t3_connect.cleanup_managed_sandbox")
        self.revoke_access = self._start("sandbox.github_app._modal.revoke_modal_access")
        self.from_id = self._start("modal.Sandbox.from_id")

    def _start(self, target: str, **kwargs):
        patcher = patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def _status(self, name: str) -> ProfileStatus:
        if name in self.get_all_clients.return_value and name != "default":
            return ProfileStatus(PROFILE_OK, None)
        return ProfileStatus(PROFILE_UNKNOWN, f"profile '{name}' is not configured")

    def _arrange(self, sandbox: MagicMock, visible: tuple, clients: dict):
        self.get_all_clients.return_value = clients
        self.from_id.reset_mock()
        self.from_id.side_effect = _visible_to(sandbox, visible)

    def _capture(self, sandbox: MagicMock, visible: tuple, clients: dict, **kwargs):
        self._arrange(sandbox, visible, clients)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            result = capture_sandbox_snapshot("sb-owned", launch_config=_launch_config(), **kwargs)
        return result, out.getvalue()

    def _cli_capture(self, sandbox: MagicMock, visible: tuple, clients: dict, **kwargs):
        # The CLI wrapper reads the launch configuration from the registry, so this test stubs that lookup.
        self._arrange(sandbox, visible, clients)
        stored = patch("sandbox.snapshots._require_sandbox_launch_config", return_value=_launch_config())
        with stored, contextlib.redirect_stdout(io.StringIO()) as out:
            image_id = cli_capture_snapshot("sb-owned", **kwargs)
        return image_id, out.getvalue()

    def test_capture_without_terminate_records_and_names_the_owner_profile(self, mock_record):
        for echo in (True, False):
            with self.subTest(echo=echo):
                mock_record.reset_mock()
                owner, sandbox = MagicMock(name="owner-client"), _sandbox("im-owned")
                clients = {"other": MagicMock(name="other-client"), "owner": owner}

                result, output = self._capture(sandbox, (owner,), clients, refuse_owner_termination=True, echo=echo)

                self.assertEqual(result.image_id, "im-owned")
                self.assertEqual(result.profile, "owner")
                self.assertEqual(mock_record.call_args.kwargs["profile"], "owner")
                if echo:
                    self.assertIn("Modal profile 'owner'", output)
                else:
                    self.assertNotIn("Modal profile", output)
                sandbox.terminate.assert_not_called()

    def test_terminate_of_a_sandbox_owned_by_another_profile_is_refused_before_any_write(self, mock_record):
        for echo in (True, False):
            with self.subTest(echo=echo):
                mock_record.reset_mock()
                owner, sandbox = MagicMock(name="owner-client"), _sandbox("im-never")
                clients = {"other": MagicMock(name="other-client"), "owner": owner}

                with self.assertRaises(SnapshotOwnerTerminationError) as refused:
                    self._capture(sandbox, (owner,), clients, terminate=True, echo=echo, refuse_owner_termination=True)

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

    def test_cli_terminate_of_another_profiles_sandbox_is_refused_and_names_the_owner(self, mock_record):
        # Wiring check: the CLI wrapper, not the test, must pass refuse_owner_termination.
        owner, sandbox = MagicMock(name="owner-client"), _sandbox("im-cli-never")
        clients = {"other": MagicMock(name="other-client"), "owner": owner}

        with self.assertRaises(SnapshotOwnerTerminationError) as refused:
            self._cli_capture(sandbox, (owner,), clients, terminate=True)

        self.assertIn("owned by Modal profile 'owner'", str(refused.exception))
        sandbox.exec.assert_not_called()
        sandbox.snapshot_filesystem.assert_not_called()
        sandbox.terminate.assert_not_called()
        mock_record.assert_not_called()
        self.cleanup_managed.assert_not_called()

    def test_cli_capture_without_terminate_goes_through_the_owner_and_records_it(self, mock_record):
        owner, sandbox = MagicMock(name="owner-client"), _sandbox("im-cli-owned")
        clients = {"other": MagicMock(name="other-client"), "owner": owner}

        image_id, output = self._cli_capture(sandbox, (owner,), clients)

        self.assertEqual(image_id, "im-cli-owned")
        self.assertEqual(mock_record.call_args.kwargs["profile"], "owner")
        self.assertIn("Modal profile 'owner'", output)
        sandbox.terminate.assert_not_called()

    def test_terminate_through_the_environment_client_is_unchanged_without_profiles(self, mock_record):
        sandbox = _sandbox("im-env")

        result, _ = self._capture(sandbox, (None,), {}, terminate=True, refuse_owner_termination=True)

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

        result, _ = self._capture(
            sandbox, (None, environment), {"default": environment}, terminate=True, refuse_owner_termination=True
        )

        self.assertEqual(result.image_id, "im-default")
        sandbox.terminate.assert_called_once()
        self.cleanup_managed.assert_called_once_with("sb-owned")

    def test_terminate_proceeds_for_a_configured_profile_the_environment_client_also_sees(self, mock_record):
        # The active profile is usually the environment's own workspace: the guard must not refuse it.
        active = MagicMock(name="active-profile-client")
        sandbox = _sandbox("im-active")

        result, _ = self._capture(
            sandbox, (None, active), {"main": active}, terminate=True, refuse_owner_termination=True
        )

        self.assertEqual(result.image_id, "im-active")
        self.assertEqual(mock_record.call_args.kwargs["profile"], "main")
        sandbox.terminate.assert_called_once()

    def test_direct_capture_terminates_through_the_owner_client_without_the_refusal_flag(self, mock_record):
        # Without refuse_owner_termination (direct callers, not the CLI or HTTP routes), the guard is not evaluated,
        # so no environment-client probe runs, and termination goes through the owner's client.
        owner, sandbox = MagicMock(name="owner-client"), _sandbox("im-default")
        clients = {"other": MagicMock(name="other-client"), "owner": owner}

        result, _ = self._capture(sandbox, (owner,), clients, terminate=True, echo=False)

        self.assertEqual(result.image_id, "im-default")
        self.assertTrue(result.terminated)
        self.assertEqual(mock_record.call_args.kwargs["profile"], "owner")
        self.assertIn(call("sb-owned", client=owner), self.from_id.call_args_list)
        self.assertNotIn(call("sb-owned"), self.from_id.call_args_list)
        sandbox.terminate.assert_called_once()
        self.cleanup_managed.assert_called_once_with("sb-owned")
        self.revoke_access.assert_called_once_with("sb-owned")

    def test_cli_capture_through_the_environment_client_records_no_profile_and_names_no_owner(self, mock_record):
        # get_all_clients lists the environment client as "default" only when no profile is configured.
        environment = MagicMock(name="environment-client")
        sandbox = _sandbox("im-cli-env")

        # None is the environment client: the owner guard's probe reaches the sandbox through it.
        image_id, output = self._cli_capture(sandbox, (None, environment), {"default": environment}, terminate=True)

        self.assertEqual(image_id, "im-cli-env")
        self.assertIsNone(mock_record.call_args.kwargs["profile"])
        self.assertNotIn("Modal profile", output)
        sandbox.terminate.assert_called_once()
        self.cleanup_managed.assert_called_once_with("sb-owned")

    def test_http_capture_through_the_environment_client_records_no_profile(self, mock_record):
        # The HTTP route reaches capture through _outcomes.capture_snapshot, which discovers the owner as the CLI does.
        environment = MagicMock(name="environment-client")
        sandbox = _sandbox("im-http-env")
        self._arrange(sandbox, (environment,), {"default": environment})

        with patch("sandbox.snapshots._require_sandbox_launch_config", return_value=_launch_config()):
            response = _outcomes.capture_snapshot("sb-owned")

        self.assertEqual(response.image_id, "im-http-env")
        self.assertIsNone(mock_record.call_args.kwargs["profile"])

    def test_explicit_unconfigured_name_served_by_the_environment_records_no_profile(self, mock_record):
        for name in ("default", "unconfigured"):
            with self.subTest(name=name):
                mock_record.reset_mock()
                environment = MagicMock(name="environment-client")
                sandbox = _sandbox("im-explicit-env")

                with patch("sandbox.profiles.get_client_for_profile", return_value=environment):
                    result, _ = self._capture(sandbox, (environment,), {}, profile=name)

                self.assertEqual(result.image_id, "im-explicit-env")
                self.assertIsNone(mock_record.call_args.kwargs["profile"])

    def test_explicit_name_of_a_configured_profile_records_that_profile(self, mock_record):
        work = MagicMock(name="work-client")
        sandbox = _sandbox("im-explicit-work")

        with patch("sandbox.profiles.get_client_for_profile", return_value=work):
            result, _ = self._capture(sandbox, (work,), {"work": work}, profile="work")

        self.assertEqual(result.profile, "work")
        self.assertEqual(mock_record.call_args.kwargs["profile"], "work")

    def test_explicit_profile_capture_without_terminate_still_captures_through_that_profile(self, mock_record):
        work = MagicMock(name="work-client")
        sandbox = _sandbox("im-explicit-capture")

        with patch("sandbox.profiles.get_client_for_profile", return_value=work):
            result, _ = self._capture(
                sandbox, (work,), {"work": work}, profile="work", refuse_owner_termination=True
            )

        self.assertEqual(result.image_id, "im-explicit-capture")
        self.assertEqual(result.profile, "work")
        self.assertEqual(mock_record.call_args.kwargs["profile"], "work")
        sandbox.terminate.assert_not_called()
        self.assertIn(call("sb-owned", client=work), self.from_id.call_args_list)
        self.assertNotIn(call("sb-owned"), self.from_id.call_args_list)

    def test_explicit_profile_terminate_of_another_profiles_sandbox_is_refused_before_any_write(self, mock_record):
        owner, sandbox = MagicMock(name="owner-client"), _sandbox("im-explicit-never")
        clients = {"other": MagicMock(name="other-client"), "owner": owner}

        with patch("sandbox.profiles.get_client_for_profile", return_value=owner):
            with self.assertRaises(SnapshotOwnerTerminationError) as refused:
                self._capture(
                    sandbox, (owner,), clients, profile="owner", terminate=True, refuse_owner_termination=True
                )

        message = str(refused.exception)
        self.assertIn("owned by Modal profile 'owner'", message)
        self.assertIn("Nothing was captured and nothing was terminated", message)
        self.assertIn("reserved to the operator (ADR 0238)", message)
        sandbox.exec.assert_not_called()
        sandbox.snapshot_filesystem.assert_not_called()
        sandbox.terminate.assert_not_called()
        self.assertTrue(sandbox.running)
        mock_record.assert_not_called()
        self.cleanup_managed.assert_not_called()
        self.revoke_access.assert_not_called()

    def test_explicit_profile_terminate_stays_refused_when_the_status_read_fails(self, mock_record):
        owner, sandbox = MagicMock(name="owner-client"), _sandbox("im-explicit-status-raises")
        self.profile_status.side_effect = RuntimeError("configuration store unreadable")

        with patch("sandbox.profiles.get_client_for_profile", return_value=owner):
            with self.assertRaises(SnapshotOwnerTerminationError) as refused:
                self._capture(
                    sandbox, (owner,), {"owner": owner}, profile="owner", terminate=True,
                    refuse_owner_termination=True,
                )

        self.assertIn("owned by Modal profile 'owner'", str(refused.exception))
        sandbox.exec.assert_not_called()
        sandbox.snapshot_filesystem.assert_not_called()
        sandbox.terminate.assert_not_called()
        self.assertTrue(sandbox.running)
        mock_record.assert_not_called()
        self.cleanup_managed.assert_not_called()

    def test_explicit_profile_terminate_proceeds_when_environment_client_sees_the_sandbox(self, mock_record):
        owner = MagicMock(name="active-profile-client")
        sandbox = _sandbox("im-explicit-active")

        with patch("sandbox.profiles.get_client_for_profile", return_value=owner):
            result, _ = self._capture(
                sandbox, (None, owner), {"main": owner}, profile="main", terminate=True,
                refuse_owner_termination=True,
            )

        self.assertEqual(result.image_id, "im-explicit-active")
        self.assertEqual(mock_record.call_args.kwargs["profile"], "main")
        sandbox.terminate.assert_called_once()

    def test_a_configured_profile_named_default_keeps_its_name(self, mock_record):
        owner = MagicMock(name="default-profile-client")
        self.profile_status.side_effect = lambda name: ProfileStatus(PROFILE_OK, None)
        sandbox = _sandbox("im-configured-default")

        result, _ = self._capture(sandbox, (owner,), {"default": owner})

        self.assertEqual(result.profile, "default")
        self.assertEqual(mock_record.call_args.kwargs["profile"], "default")

    def test_incomplete_credentials_leave_the_profile_out_so_no_profile_name_is_kept(self, mock_record):
        # get_all_clients omits a configured name whose credentials are incomplete (it never falls back to the
        # environment client under that name), so capture goes through the default target and keeps no name.
        self.profile_status.side_effect = lambda name: ProfileStatus(PROFILE_CREDENTIAL_LESS, f"{name} has no token")
        sandbox = _sandbox("im-credential-less")

        _, output = self._capture(
            sandbox,
            (None,),
            {},
            terminate=True,
            refuse_owner_termination=True,
            echo=True,
        )

        self.assertIsNone(mock_record.call_args.kwargs["profile"])
        self.assertNotIn("Modal profile", output)
        sandbox.terminate.assert_called_once()

    def test_an_unreadable_profile_configuration_records_no_profile_and_still_captures(self, mock_record):
        # Reading the configuration can fail (the Factory Host store). The capture goes on, unattributed.
        owner = MagicMock(name="owner-client")
        self.profile_status.side_effect = RuntimeError("configuration store unreadable")
        sandbox = _sandbox("im-unreadable")

        result, _ = self._capture(sandbox, (owner,), {"owner": owner})

        self.assertEqual(result.image_id, "im-unreadable")
        self.assertIsNone(mock_record.call_args.kwargs["profile"])

    def test_cli_terminate_stays_refused_when_the_status_read_fails_after_discovery(self, mock_record):
        # Discovery reached the sandbox through profile "owner"'s own client. A read that fails at attribution must not
        # clear the owner the guard keys on, or the CLI would terminate another profile's sandbox.
        owner, sandbox = MagicMock(name="owner-client"), _sandbox("im-status-raises")
        self.profile_status.side_effect = RuntimeError("configuration store unreadable")

        with self.assertRaises(SnapshotOwnerTerminationError) as refused:
            self._cli_capture(sandbox, (owner,), {"owner": owner}, terminate=True)

        self.assertIn("owned by Modal profile 'owner'", str(refused.exception))
        sandbox.exec.assert_not_called()
        sandbox.snapshot_filesystem.assert_not_called()
        sandbox.terminate.assert_not_called()
        mock_record.assert_not_called()
        self.cleanup_managed.assert_not_called()


@patch("sandbox.snapshots.record_snapshot")
class TestSnapshotRouteOwnerTermination(unittest.TestCase):
    """Dashboard and Factory Host snapshot routes refuse another profile's termination before capture (HTTP 409)."""

    def setUp(self):
        self.env_patcher = patch.dict(
            os.environ, {"WEB_UI_USERNAME": "testadmin", "WEB_UI_PASSWORD": "testpassword"}
        )
        self.env_patcher.start()
        self.addCleanup(self.env_patcher.stop)
        auth = base64.b64encode(b"testadmin:testpassword").decode("utf-8")
        self.client = TestClient(app, headers={"Authorization": f"Basic {auth}"})
        self.get_all_clients = self._start("sandbox.profiles.get_all_clients", return_value={})
        self.profile_status = self._start("sandbox.profiles.get_profile_status", side_effect=self._status)
        self.cleanup_managed = self._start("sandbox.t3_connect.cleanup_managed_sandbox")
        self.revoke_access = self._start("sandbox.github_app._modal.revoke_modal_access")
        self.from_id = self._start("modal.Sandbox.from_id")
        self._start("sandbox.snapshots._require_sandbox_launch_config", return_value=_launch_config())

    def _start(self, target: str, **kwargs):
        patcher = patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def _status(self, name: str) -> ProfileStatus:
        if name in self.get_all_clients.return_value and name != "default":
            return ProfileStatus(PROFILE_OK, None)
        return ProfileStatus(PROFILE_UNKNOWN, f"profile '{name}' is not configured")

    def _arrange_owner_only(self, sandbox: MagicMock):
        owner = MagicMock(name="owner-client")
        self.get_all_clients.return_value = {"other": MagicMock(name="other-client"), "owner": owner}
        self.from_id.reset_mock()
        self.from_id.side_effect = _visible_to(sandbox, (owner,))
        return owner

    def _assert_refused_before_any_write(self, sandbox: MagicMock, response, mock_record):
        self.assertEqual(response.status_code, 409)
        detail = response.json()["detail"]
        self.assertIn("owned by Modal profile 'owner'", detail)
        self.assertIn("Nothing was captured and nothing was terminated", detail)
        sandbox.exec.assert_not_called()
        sandbox.snapshot_filesystem.assert_not_called()
        sandbox.terminate.assert_not_called()
        self.assertTrue(sandbox.running)
        mock_record.assert_not_called()
        self.cleanup_managed.assert_not_called()
        self.revoke_access.assert_not_called()

    def test_dashboard_snapshot_terminate_without_profile_is_refused_before_capture(self, mock_record):
        sandbox = _sandbox("im-dashboard-omitted")
        self._arrange_owner_only(sandbox)

        response = self.client.post("/api/sandboxes/sb-owned/snapshot", json={"terminate": True})

        self._assert_refused_before_any_write(sandbox, response, mock_record)

    def test_dashboard_snapshot_terminate_with_explicit_profile_is_refused_before_capture(self, mock_record):
        sandbox = _sandbox("im-dashboard-explicit")
        owner = self._arrange_owner_only(sandbox)

        with patch("sandbox.profiles.get_client_for_profile", return_value=owner):
            response = self.client.post(
                "/api/sandboxes/sb-owned/snapshot", json={"terminate": True, "profile": "owner"}
            )

        self._assert_refused_before_any_write(sandbox, response, mock_record)

    def test_host_snapshot_terminate_is_refused_before_capture(self, mock_record):
        sandbox = _sandbox("im-host")
        self._arrange_owner_only(sandbox)

        response = self.client.post("/snapshot", json={"sandbox_id": "sb-owned", "terminate": True})

        self._assert_refused_before_any_write(sandbox, response, mock_record)
