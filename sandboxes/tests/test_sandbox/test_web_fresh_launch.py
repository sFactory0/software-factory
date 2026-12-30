"""Tests for Modal Sandbox Runner Web UI Fresh Sandbox Launch enhancements."""

from __future__ import annotations

import base64
import json
import os
import unittest
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.web import FreshSandboxLaunchPayload, SnapshotLaunchPayload, app

pytestmark = pytest.mark.slow_sandbox


class TestWebFreshLaunch(unittest.TestCase):
    def setUp(self):
        self.env_patcher = patch.dict(
            os.environ,
            {
                "WEB_UI_USERNAME": "testadmin",
                "WEB_UI_PASSWORD": "testpassword",
            },
        )
        self.env_patcher.start()
        auth_bytes = base64.b64encode(b"testadmin:testpassword").decode("utf-8")
        self.client = TestClient(app, headers={"Authorization": f"Basic {auth_bytes}"})

    def tearDown(self):
        self.env_patcher.stop()

    def test_payload_model_defaults(self):
        fresh = FreshSandboxLaunchPayload()
        self.assertFalse(fresh.admin)
        self.assertFalse(fresh.sops)
        self.assertFalse(fresh.modal)
        self.assertFalse(fresh.t3_connect)
        self.assertNotIn("t3", FreshSandboxLaunchPayload.model_fields)

        snap = SnapshotLaunchPayload()
        self.assertFalse(snap.admin)
        self.assertFalse(snap.sops)
        self.assertFalse(snap.modal)
        self.assertNotIn("t3", SnapshotLaunchPayload.model_fields)
        self.assertNotIn("t3_connect", SnapshotLaunchPayload.model_fields)

    def _launch_request(self, payload: dict) -> LaunchRequest:
        with patch("sandbox.launcher.launch_sandbox") as mock_launch:
            mock_launch.return_value = (
                MagicMock(),
                LaunchResponse(sandbox_id="sb-tooling", app_name="app", sandbox_name="app-1"),
            )
            res = self.client.post("/api/sandboxes", json=payload)
        self.assertEqual(res.status_code, 200)
        return mock_launch.call_args[0][0]

    def test_fresh_admin_launch_defaults_tooling_on_for_every_repository_and_standalone(self):
        for payload in (
            {"mode": "repo", "repo": "software-factory", "admin": True},
            {"mode": "repo", "repo": "another-project", "admin": True},
            {"mode": "repo", "repo": "other-org/software-factory-copy", "admin": True},
            {"mode": "standalone", "name": "demo", "admin": True},
        ):
            with self.subTest(payload=payload):
                req = self._launch_request(payload)
                self.assertTrue(req.admin)
                self.assertTrue(req.modal)
                self.assertTrue(req.sops)

    def test_fresh_launch_leaves_tooling_off_without_admin_even_for_software_factory(self):
        for payload in (
            {"mode": "repo", "repo": "software-factory"},
            {"mode": "repo", "repo": "sFactory0/software-factory"},
            {"mode": "repo", "repo": "another-project"},
            {"mode": "repo", "repo": "other-org/software-factory-copy", "admin": False},
            {"mode": "standalone", "name": "demo"},
        ):
            with self.subTest(payload=payload):
                req = self._launch_request(payload)
                self.assertFalse(req.admin)
                self.assertFalse(req.modal)
                self.assertFalse(req.sops)

    def test_admin_tooling_defaults_respect_backend_support(self):
        for backend, expected in (("openshell", (True, False)), ("docker", (True, False))):
            with self.subTest(backend=backend):
                payload = {"mode": "repo", "repo": "another-project", "admin": True, "backend": backend}
                if backend == "openshell":
                    payload["backend_device"] = "device-1"
                req = self._launch_request(payload)
                self.assertEqual((req.modal, req.sops), expected)

    def test_fresh_launch_keeps_explicit_tooling_fields(self):
        cases = (
            ({"modal": False, "sops": False}, (False, False)),
            ({"modal": True, "sops": True}, (True, True)),
            ({"modal": False}, (False, True)),
            ({"sops": True}, (True, True)),
        )
        for fields, expected in cases:
            with self.subTest(fields=fields):
                req = self._launch_request({"mode": "repo", "repo": "software-factory", "admin": True, **fields})
                self.assertEqual((req.modal, req.sops), expected)

        elsewhere = self._launch_request({"mode": "repo", "repo": "another-project", "modal": True})
        self.assertTrue(elsewhere.modal)
        self.assertFalse(elsewhere.sops)

    @patch("sandbox.launcher.launch_sandbox")
    def test_launch_fresh_sandbox_propagates_sops(self, mock_launch):
        mock_response = LaunchResponse(
            sandbox_id="sb-sops-test",
            app_name="software-factory",
            sandbox_name="software-factory-1234",
            is_vm=False,
            sops_enabled=True,
        )
        mock_launch.return_value = (MagicMock(), mock_response)

        payload = {
            "mode": "repo",
            "repo": "software-factory",
            "sops": True,
            "modal": True,
        }
        res = self.client.post("/api/sandboxes", json=payload)
        self.assertEqual(res.status_code, 200)
        mock_launch.assert_called_once()
        req: LaunchRequest = mock_launch.call_args[0][0]
        self.assertTrue(req.sops)
        self.assertTrue(req.modal)

    @patch("sandbox.launcher.launch_sandbox")
    def test_launch_stream_success(self, mock_launch):
        def fake_launch(req, client=None, log_cb=None):
            if log_cb:
                log_cb("▶ Launching container...")
                log_cb("✓ Services online.")
            return MagicMock(), LaunchResponse(
                sandbox_id="sb-stream-ok",
                app_name="software-factory",
                sandbox_name="software-factory-abcd",
                is_vm=False,
            )

        mock_launch.side_effect = fake_launch

        payload = {
            "mode": "repo",
            "repo": "software-factory",
            "sops": True,
            "modal": True,
            "t3": True,
        }
        res = self.client.post("/api/sandboxes/stream", json=payload)
        self.assertEqual(res.status_code, 200)
        self.assertIn("text/event-stream", res.headers["content-type"])

        raw_events = [line for line in res.text.split("\n\n") if line.strip()]
        events = []
        for raw in raw_events:
            for l in raw.split("\n"):
                if l.startswith("data: "):
                    events.append(json.loads(l[6:]))

        types = [e["type"] for e in events]
        self.assertIn("log", types)
        self.assertIn("done", types)
        done_evt = next(e for e in events if e["type"] == "done")
        self.assertEqual(done_evt["response"]["sandbox_id"], "sb-stream-ok")

    def test_fresh_launch_auto_links_only_when_t3_connect_is_requested(self):
        seen = []

        def fake_launch(req, **kwargs):
            return MagicMock(), LaunchResponse(
                sandbox_id=f"sb-link-{len(seen)}", app_name="app", sandbox_name="app-1",
            )

        def auto_link(response, *, enabled, profile):
            seen.append(enabled)
            return response

        with patch("sandbox.launcher.launch_sandbox", side_effect=fake_launch), \
                patch("sandbox.web.auto_link_launch", side_effect=auto_link):
            for extra in ({}, {"t3_connect": False}, {"t3_connect": True}):
                res = self.client.post("/api/sandboxes", json={"mode": "standalone", "name": "demo", **extra})
                self.assertEqual(res.status_code, 200)
        self.assertEqual(seen, [False, False, True])

    def test_launch_stream_auto_links_only_when_t3_connect_is_requested(self):
        seen = []

        def fake_launch(req, **kwargs):
            return MagicMock(), LaunchResponse(
                sandbox_id=f"sb-stream-link-{len(seen)}", app_name="app", sandbox_name="app-1",
            )

        def auto_link(response, *, enabled, profile, log_cb=None):
            seen.append(enabled)
            return response

        with patch("sandbox.launcher.launch_sandbox", side_effect=fake_launch), \
                patch("sandbox.t3_connect.auto_link_launch", side_effect=auto_link):
            for extra in ({}, {"t3_connect": False}, {"t3_connect": True}):
                res = self.client.post(
                    "/api/sandboxes/stream", json={"mode": "standalone", "name": "demo", **extra},
                )
                self.assertEqual(res.status_code, 200)
                events = [
                    json.loads(line[6:])
                    for raw in res.text.split("\n\n") if raw.strip()
                    for line in raw.split("\n") if line.startswith("data: ")
                ]
                self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(seen, [False, False, True])

    def test_launch_stream_validation_error(self):
        res = self.client.post("/api/sandboxes/stream", json={"mode": "repo", "repo": ""})
        self.assertEqual(res.status_code, 200)
        raw_events = [line for line in res.text.split("\n\n") if line.strip()]
        events = [json.loads(l[6:]) for raw in raw_events for l in raw.split("\n") if l.startswith("data: ")]
        err_evt = next(e for e in events if e["type"] == "error")
        self.assertIn("Target repository is required", err_evt["detail"])

    @patch("sandbox.launcher.launch_sandbox")
    def test_launch_stream_exception_handling(self, mock_launch):
        mock_launch.side_effect = RuntimeError("Failed to clone repository")
        payload = {"mode": "repo", "repo": "broken-repo"}
        res = self.client.post("/api/sandboxes/stream", json=payload)
        self.assertEqual(res.status_code, 200)
        raw_events = [line for line in res.text.split("\n\n") if line.strip()]
        events = [json.loads(l[6:]) for raw in raw_events for l in raw.split("\n") if l.startswith("data: ")]
        err_evt = next(e for e in events if e["type"] == "error")
        self.assertIn("Failed to clone repository", err_evt["detail"])
