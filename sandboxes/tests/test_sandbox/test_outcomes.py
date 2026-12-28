"""Tests for sandbox._outcomes: launch and snapshot outcomes become HTTP responses in one place.

Dependencies are patched at their definition sites (`sandbox.launcher.launch_sandbox`,
`sandbox.snapshots.capture_sandbox_snapshot`, `sandbox.profiles.get_client_for_profile`),
never at a route module's import names, so the tests hold for every route that
crosses the seam.
"""

from __future__ import annotations

import base64
import json
import os
import unittest
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
import modal

from sandbox import _outcomes
from sandbox.config import DEFAULT_SNAPSHOT_TIMEOUT
from sandbox.core import LaunchRequest, LaunchResponse, SnapshotResponse
from sandbox.profiles import ProfileConfigError
from sandbox.snapshots import SnapshotResult
from sandbox.web import app

pytestmark = pytest.mark.slow_sandbox


LAUNCH = "sandbox.launcher.launch_sandbox"
CLIENT_FOR_PROFILE = "sandbox.profiles.get_client_for_profile"
CAPTURE = "sandbox.snapshots.capture_sandbox_snapshot"


def _credential_detail(message: str) -> str:
    return f"Factory Backend missing credentials: {message}. Ensure GH_TOKEN is present in .env and redeploy."


# One failure class, one (status, detail), on every surface.
LAUNCH_FAILURES = [
    (ValueError("--memory can only be used with --vm."), 400, "--memory can only be used with --vm."),
    (FileNotFoundError("Snapshot im-1 not found"), 404, "Snapshot im-1 not found"),
    (
        FileNotFoundError("GitHub credentials (GH_TOKEN) not found."),
        500,
        _credential_detail("GitHub credentials (GH_TOKEN) not found."),
    ),
    (
        FileNotFoundError("secrets/github-orgs.env is missing"),
        500,
        _credential_detail("secrets/github-orgs.env is missing"),
    ),
    (
        FileNotFoundError("gh_token absent from the staged config"),
        500,
        _credential_detail("gh_token absent from the staged config"),
    ),
    (modal.exception.AlreadyExistsError("sandbox active"), 409, "Sandbox already exists: sandbox active"),
    (RuntimeError("Failed to clone repository"), 500, "Failed to launch sandbox: Failed to clone repository"),
]


def _launch_response(sandbox_id: str = "sb-1") -> LaunchResponse:
    return LaunchResponse(sandbox_id=sandbox_id, app_name="demo", sandbox_name="demo-1234")


def _snapshot_result() -> SnapshotResult:
    return SnapshotResult(
        sandbox_id="sb-abc",
        image_id="im-xyz",
        ttl_days=14,
        ttl_seconds=1209600,
        terminated=False,
        rootfs_bytes=2048,
    )


class TestOutcomesInterface(unittest.TestCase):
    @patch(CLIENT_FOR_PROFILE)
    @patch(LAUNCH)
    def test_launch_returns_response_and_forwards_log_callback(self, mock_launch, mock_client_for):
        mock_launch.return_value = (MagicMock(), _launch_response())
        environment = MagicMock(name="environment-client")
        mock_client_for.return_value = environment
        req = LaunchRequest(name="demo")
        log_cb = MagicMock()

        response = _outcomes.launch(req, log_cb=log_cb)

        self.assertEqual(response.sandbox_id, "sb-1")
        mock_client_for.assert_called_once_with(None)
        mock_launch.assert_called_once_with(req, client=environment, log_cb=log_cb)

    @patch(CLIENT_FOR_PROFILE)
    @patch(LAUNCH)
    def test_launch_creates_sandbox_under_the_resolved_profile_client(self, mock_launch, mock_client_for):
        mock_launch.return_value = (MagicMock(), _launch_response())
        profile_client = MagicMock(name="profile-client")
        mock_client_for.return_value = profile_client

        _outcomes.launch(LaunchRequest(name="demo"), profile="team-a")

        mock_client_for.assert_called_once_with("team-a")
        self.assertIs(mock_launch.call_args.kwargs["client"], profile_client)

    @patch(CLIENT_FOR_PROFILE)
    @patch(LAUNCH)
    def test_launch_without_profile_leaves_request_profile_to_the_launcher(self, mock_launch, mock_client_for):
        mock_launch.return_value = (MagicMock(), _launch_response())
        req = LaunchRequest(name="demo", profile="cli-profile")

        _outcomes.launch(req)

        mock_client_for.assert_not_called()
        self.assertIsNone(mock_launch.call_args.kwargs["client"])
        self.assertEqual(mock_launch.call_args.args[0].profile, "cli-profile")

    @patch(CLIENT_FOR_PROFILE, side_effect=RuntimeError("no credentials for ghost"))
    @patch(LAUNCH)
    def test_invalid_profile_is_a_400_and_never_launches(self, mock_launch, _mock_client_for):
        with self.assertRaises(HTTPException) as caught:
            _outcomes.launch(LaunchRequest(name="demo"), profile="ghost")

        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(caught.exception.detail, "Invalid profile 'ghost': no credentials for ghost")
        mock_launch.assert_not_called()

    @patch(CLIENT_FOR_PROFILE, side_effect=RuntimeError("profile 'legacy' has no token credentials"))
    @patch(LAUNCH)
    def test_unusable_active_profile_is_a_400_and_never_launches(self, mock_launch, mock_client_for):
        with self.assertRaises(HTTPException) as caught:
            _outcomes.launch(LaunchRequest(name="demo"))

        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(
            caught.exception.detail, "Invalid active profile: profile 'legacy' has no token credentials"
        )
        mock_client_for.assert_called_once_with(None)
        mock_launch.assert_not_called()

    @patch(LAUNCH)
    def test_launch_failure_classes_map_to_one_status_and_detail(self, mock_launch):
        for exc, status_code, detail in LAUNCH_FAILURES:
            with self.subTest(failure=repr(exc)):
                mock_launch.side_effect = exc
                with self.assertRaises(HTTPException) as caught:
                    _outcomes.launch(LaunchRequest(name="demo"))
                self.assertEqual(caught.exception.status_code, status_code)
                self.assertEqual(caught.exception.detail, detail)

    @patch(CAPTURE)
    def test_capture_snapshot_returns_response_and_forwards_profile(self, mock_capture):
        mock_capture.return_value = _snapshot_result()

        response = _outcomes.capture_snapshot(
            "sb-abc", ttl_days=14, terminate=True, name="test-snap", profile="prof-x", timeout=90,
        )

        self.assertIsInstance(response, SnapshotResponse)
        self.assertEqual((response.sandbox_id, response.image_id, response.rootfs_bytes), ("sb-abc", "im-xyz", 2048))
        mock_capture.assert_called_once_with(
            sandbox_id="sb-abc", ttl_days=14, terminate=True, name="test-snap",
            profile="prof-x", timeout=90, echo=False, refuse_owner_termination=True,
        )

    @patch(CAPTURE)
    def test_capture_snapshot_without_profile_lets_capture_discover_the_owner(self, mock_capture):
        mock_capture.return_value = _snapshot_result()

        _outcomes.capture_snapshot("sb-abc")

        mock_capture.assert_called_once_with(
            sandbox_id="sb-abc", ttl_days=30, terminate=False, name="", profile=None,
            timeout=DEFAULT_SNAPSHOT_TIMEOUT, echo=False, refuse_owner_termination=True,
        )

    @patch(CAPTURE, side_effect=RuntimeError("boom"))
    def test_capture_failure_is_a_500(self, _mock_capture):
        with self.assertRaises(HTTPException) as caught:
            _outcomes.capture_snapshot("sb-abc", profile="prof-x")

        self.assertEqual(caught.exception.status_code, 500)
        self.assertEqual(caught.exception.detail, "Snapshot capture failed: boom")

    @patch(CAPTURE, side_effect=ProfileConfigError("profile 'legacy' has no token credentials"))
    def test_unusable_active_profile_capture_is_a_500(self, _mock_capture):
        with self.assertRaises(HTTPException) as caught:
            _outcomes.capture_snapshot("sb-abc")

        self.assertEqual(caught.exception.status_code, 500)
        self.assertEqual(
            caught.exception.detail, "Snapshot capture failed: profile 'legacy' has no token credentials"
        )

    def test_dependencies_are_resolved_at_their_definition_sites(self):
        # `_outcomes` is imported above, before any patch below is applied. A stale
        # `from sandbox.launcher import launch_sandbox` style reference inside it would
        # ignore these patches and reach the real launcher, so this test would fail.
        with (
            patch(LAUNCH, return_value=(MagicMock(), _launch_response())) as mock_launch,
            patch(CLIENT_FOR_PROFILE, return_value=MagicMock()) as mock_client_for,
            patch(CAPTURE, return_value=_snapshot_result()) as mock_capture,
        ):
            _outcomes.launch(LaunchRequest(name="demo"), profile="team-a")
            _outcomes.capture_snapshot("sb-abc")

        mock_client_for.assert_called_once_with("team-a")
        mock_launch.assert_called_once()
        mock_capture.assert_called_once()


class TestLaunchSurfacesShareOutcomes(unittest.TestCase):
    """Every launch route and snapshot route yields the same outcome for the same failure."""

    JSON_LAUNCH_SURFACES = {
        "fresh sandbox": ("/api/sandboxes", {"mode": "standalone", "name": "demo"}),
        "snapshot launch": ("/api/snapshots/im-1/launch", {}),
        "host launch": ("/launch", {"name": "demo"}),
    }
    STREAM_SURFACE = ("/api/sandboxes/stream", {"mode": "standalone", "name": "demo"})

    def setUp(self):
        self.env_patcher = patch.dict(os.environ, {"WEB_UI_USERNAME": "testadmin", "WEB_UI_PASSWORD": "testpassword"})
        self.env_patcher.start()
        self.snapshot_patcher = patch(
            "sandbox.snapshots.get_snapshot",
            return_value={
                "image_id": "im-1",
                "launch_config": {
                    "vm": False, "memory": None, "modal": False, "sops": False,
                    "react_native": False, "metro_port": 8081, "no_cloudflare": False,
                    "xfce": False, "xfce_port": 3000, "xfce_password": None,
                    "testing": False, "repo": None, "github_branch": None,
                },
            },
        )
        self.snapshot_patcher.start()
        auth = base64.b64encode(b"testadmin:testpassword").decode("utf-8")
        self.client = TestClient(app, headers={"Authorization": f"Basic {auth}"})

    def tearDown(self):
        self.snapshot_patcher.stop()
        self.env_patcher.stop()

    def _stream_error_detail(self, payload: dict) -> str:
        res = self.client.post(self.STREAM_SURFACE[0], json=payload)
        self.assertEqual(res.status_code, 200)
        events = [json.loads(line[6:]) for line in res.text.split("\n") if line.startswith("data: ")]
        return next(event for event in events if event["type"] == "error")["detail"]

    @patch(LAUNCH)
    def test_launch_failures_have_one_status_and_detail_on_every_surface(self, mock_launch):
        for exc, status_code, detail in LAUNCH_FAILURES:
            mock_launch.side_effect = exc
            for surface, (path, payload) in self.JSON_LAUNCH_SURFACES.items():
                with self.subTest(failure=repr(exc), surface=surface):
                    res = self.client.post(path, json=payload)
                    self.assertEqual(res.status_code, status_code)
                    self.assertEqual(res.json()["detail"], detail)
            with self.subTest(failure=repr(exc), surface="streamed launch"):
                self.assertEqual(self._stream_error_detail(self.STREAM_SURFACE[1]), detail)

    @patch(LAUNCH)
    @patch(CLIENT_FOR_PROFILE, side_effect=RuntimeError("no credentials for ghost"))
    def test_dashboard_launches_reject_an_invalid_profile_before_launching(self, _mock_client_for, mock_launch):
        expected = "Invalid profile 'ghost': no credentials for ghost"
        for surface in ("fresh sandbox", "snapshot launch"):
            path, payload = self.JSON_LAUNCH_SURFACES[surface]
            with self.subTest(surface=surface):
                res = self.client.post(path, json={**payload, "profile": "ghost"})
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.json()["detail"], expected)
        with self.subTest(surface="streamed launch"):
            self.assertEqual(self._stream_error_detail({**self.STREAM_SURFACE[1], "profile": "ghost"}), expected)
        mock_launch.assert_not_called()

    @patch(LAUNCH)
    @patch(CLIENT_FOR_PROFILE)
    def test_host_launch_leaves_profile_resolution_to_the_launcher(self, mock_client_for, mock_launch):
        mock_launch.return_value = (MagicMock(), _launch_response())

        res = self.client.post("/launch", json={"name": "demo", "profile": "cli-profile"})

        self.assertEqual(res.status_code, 200)
        mock_client_for.assert_not_called()
        self.assertIsNone(mock_launch.call_args.kwargs["client"])
        self.assertEqual(mock_launch.call_args.args[0].profile, "cli-profile")

    @patch(CAPTURE)
    def test_dashboard_snapshot_passes_its_profile_to_capture(self, mock_capture):
        mock_capture.return_value = _snapshot_result()

        res = self.client.post(
            "/api/sandboxes/sb-abc/snapshot",
            json={"name": "test-snap", "ttl_days": 14, "terminate": False, "profile": "prof-x"},
        )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["image_id"], "im-xyz")
        self.assertEqual(res.json()["ttl_days"], 14)
        mock_capture.assert_called_once_with(
            sandbox_id="sb-abc", ttl_days=14, terminate=False, name="test-snap",
            profile="prof-x", timeout=DEFAULT_SNAPSHOT_TIMEOUT, echo=False,
            refuse_owner_termination=True,
        )

    @patch(CAPTURE)
    def test_host_snapshot_reaches_capture_without_a_profile(self, mock_capture):
        mock_capture.return_value = _snapshot_result()

        res = self.client.post("/snapshot", json={"sandbox_id": "sb-abc", "ttl_days": 15, "terminate": True})

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["image_id"], "im-xyz")
        mock_capture.assert_called_once_with(
            sandbox_id="sb-abc", ttl_days=15, terminate=True, name="", profile=None,
            timeout=DEFAULT_SNAPSHOT_TIMEOUT, echo=False, refuse_owner_termination=True,
        )

    @patch(CAPTURE, side_effect=RuntimeError("boom"))
    def test_snapshot_failures_have_one_status_and_detail_on_both_routes(self, _mock_capture):
        routes = {
            "dashboard snapshot": ("/api/sandboxes/sb-abc/snapshot", {}),
            "host snapshot": ("/snapshot", {"sandbox_id": "sb-abc"}),
        }
        for surface, (path, payload) in routes.items():
            with self.subTest(surface=surface):
                res = self.client.post(path, json=payload)
                self.assertEqual(res.status_code, 500)
                self.assertEqual(res.json()["detail"], "Snapshot capture failed: boom")


class TestLaunchFailureMapping(unittest.TestCase):
    """Pins `_launch_failure` for each exception class: status, detail and precedence."""

    def _map(self, exc: Exception) -> tuple[int, str]:
        http = _outcomes._launch_failure(exc)
        return http.status_code, http.detail

    def test_value_errors_are_400_with_their_message(self):
        self.assertEqual(self._map(ValueError("bad option")), (400, "bad option"))
        self.assertEqual(self._map(ValueError("Unknown Provider in sign_ins: gemini")), (400, "Unknown Provider in sign_ins: gemini"))

    def test_file_not_found_with_a_credential_marker_is_500_with_the_credential_detail(self):
        # Markers match case-insensitively against the message, in any position.
        for message in (
            "GitHub CREDENTIALS (GH_TOKEN) not found.",
            "secrets/GitHub-Orgs.env is missing",
            "GH_TOKEN absent from the staged config",
            "gh_token absent",
            "missing credentials file",
        ):
            with self.subTest(message=message):
                self.assertEqual(self._map(FileNotFoundError(message)), (500, _credential_detail(message)))

    def test_file_not_found_without_a_credential_marker_is_404_with_its_message(self):
        for message in ("Snapshot im-1 not found", "credential store is empty", "no such file: config.toml"):
            with self.subTest(message=message):
                self.assertEqual(self._map(FileNotFoundError(message)), (404, message))

    def test_already_exists_is_409_with_the_sandbox_prefix(self):
        self.assertEqual(
            self._map(modal.exception.AlreadyExistsError("sandbox active")),
            (409, "Sandbox already exists: sandbox active"),
        )

    def test_everything_else_is_500_with_the_generic_prefix(self):
        self.assertEqual(self._map(RuntimeError("boom")), (500, "Failed to launch sandbox: boom"))
        self.assertEqual(self._map(PermissionError("denied")), (500, "Failed to launch sandbox: denied"))
        self.assertEqual(self._map(KeyError("gone")), (500, "Failed to launch sandbox: 'gone'"))


class TestFailureRuleValidation(unittest.TestCase):
    CATCH_ALL = _outcomes.FailureRule(Exception, 500)

    def test_an_empty_table_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "empty"):
            _outcomes.validate_failure_rules(())

    def test_a_status_outside_400_to_599_is_rejected(self):
        for bad in (200, 399, 600):
            with self.subTest(status=bad):
                with self.assertRaisesRegex(ValueError, "not 400-599"):
                    _outcomes.validate_failure_rules((_outcomes.FailureRule(ValueError, bad), self.CATCH_ALL))

    def test_a_repeated_matcher_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate launch failure matcher"):
            _outcomes.validate_failure_rules((
                _outcomes.FailureRule(ValueError, 400),
                _outcomes.FailureRule(ValueError, 422),
                self.CATCH_ALL,
            ))

    def test_the_last_row_must_be_the_catch_all(self):
        with self.assertRaisesRegex(ValueError, "catch-all"):
            _outcomes.validate_failure_rules((_outcomes.FailureRule(ValueError, 400),))
        with self.assertRaisesRegex(ValueError, "catch-all"):
            _outcomes.validate_failure_rules((self.CATCH_ALL, _outcomes.FailureRule(ValueError, 400)))


if __name__ == "__main__":
    unittest.main()
