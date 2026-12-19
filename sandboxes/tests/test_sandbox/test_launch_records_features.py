"""Every Factory Backend launch route records the sandbox's Sandbox Features (ADR 0121)."""

from __future__ import annotations

import base64
import json
import os
import unittest
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from sandbox.apps._store import get_default_store
from sandbox.core import LaunchResponse
from sandbox.web import app

pytestmark = pytest.mark.slow_sandbox


LAUNCH = "sandbox.launcher.launch_sandbox"


def _response(sandbox_id: str = "sb-new") -> LaunchResponse:
    return LaunchResponse(
        sandbox_id=sandbox_id, app_name="demo", sandbox_name=f"demo-{sandbox_id}", t3_url=f"https://t3.example/{sandbox_id}"
    )


class TestLaunchRoutesRecordSandboxFeatures(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"WEB_UI_USERNAME": "testadmin", "WEB_UI_PASSWORD": "testpassword"})
        env.start()
        self.addCleanup(env.stop)
        auth = base64.b64encode(b"testadmin:testpassword").decode("utf-8")
        self.client = TestClient(app, headers={"Authorization": f"Basic {auth}"})
        self.store = get_default_store()

    def _recorded(self):
        records = self.store.list_sandbox_features()
        self.assertEqual(len(records), 1, records)
        return records[0]

    @patch(LAUNCH)
    def test_sandboxes_tab_launch_records_features_and_origin(self, mock_launch):
        mock_launch.return_value = (MagicMock(), _response())

        res = self.client.post("/api/sandboxes", json={
            "mode": "standalone", "name": "demo", "vm": True, "memory": 2, "react_native": True,
            "testing": True, "t3": True, "modal": True, "sops": False,
        })

        self.assertEqual(res.status_code, 200)
        rec = self._recorded()
        self.assertEqual((rec.sandbox_id, rec.origin, rec.status), ("sb-new", "sandboxes", "ready"))
        self.assertEqual((rec.vm, rec.memory, rec.react_native, rec.testing), (True, 2, True, True))
        self.assertEqual((rec.t3, rec.modal, rec.sops, rec.t3_persist), (True, True, False, True))
        self.assertEqual(rec.t3_url, "https://t3.example/sb-new")

    @patch(LAUNCH)
    def test_the_profile_the_dashboard_launched_under_is_recorded(self, mock_launch):
        mock_launch.return_value = (MagicMock(), _response())
        with patch("sandbox.profiles.get_client_for_profile"):
            res = self.client.post("/api/sandboxes", json={"mode": "standalone", "name": "demo", "profile": "alpha"})

        self.assertEqual(res.status_code, 200)
        self.assertEqual(self._recorded().profile, "alpha")

    @patch("sandbox.web.auto_link_launch", side_effect=lambda response, **_kwargs: response)
    @patch(LAUNCH)
    def test_an_openshell_launch_forwards_the_backend_and_device_without_a_modal_profile(self, mock_launch, _link):
        response = _response()
        response.backend, response.device_id, response.device_name = "openshell", "device-1", "laptop"
        mock_launch.return_value = (MagicMock(), response)

        res = self.client.post("/api/sandboxes", json={
            "mode": "repo", "repo": "software-factory", "backend": "openshell",
            "backend_device": "device-1", "profile": "alpha",
        })

        self.assertEqual(res.status_code, 200, res.text)
        request = mock_launch.call_args.args[0]
        self.assertEqual((request.backend, request.backend_device), ("openshell", "device-1"))
        self.assertFalse(request.sops)
        self.assertIsNone(mock_launch.call_args.kwargs["client"])
        record = self._recorded()
        self.assertEqual((record.backend, record.device_id, record.device_name), ("openshell", "device-1", "laptop"))

    @patch(LAUNCH)
    def test_streaming_launch_records_features(self, mock_launch):
        mock_launch.return_value = (MagicMock(), _response("sb-stream"))

        res = self.client.post("/api/sandboxes/stream", json={"mode": "standalone", "name": "demo", "browser": True})

        events = [json.loads(line[6:]) for line in res.text.split("\n") if line.startswith("data: ")]
        self.assertEqual(events[-1]["type"], "done")
        rec = self._recorded()
        self.assertEqual((rec.sandbox_id, rec.origin, rec.browser), ("sb-stream", "sandboxes", True))

    @patch("sandbox.snapshots.get_snapshot")
    @patch(LAUNCH)
    def test_snapshot_launch_records_the_resume_options(self, mock_launch, mock_get_snapshot):
        mock_get_snapshot.return_value = {
            "image_id": "im-1",
            "launch_config": {
                "vm": True, "memory": 1, "modal": True, "sops": False,
                "react_native": False, "metro_port": 8081, "no_cloudflare": False,
                "xfce": False, "xfce_port": 3000, "xfce_password": None,
                "testing": False, "repo": None, "github_branch": None,
            },
        }
        mock_launch.return_value = (MagicMock(), _response("sb-snap"))

        res = self.client.post("/api/snapshots/im-1/launch", json={"name": "resumed", "vm": True, "modal": True, "sops": False})

        self.assertEqual(res.status_code, 200)
        rec = self._recorded()
        self.assertEqual((rec.sandbox_id, rec.origin), ("sb-snap", "snapshot"))
        self.assertEqual((rec.vm, rec.modal, rec.sops, rec.react_native), (True, True, False, False))
        self.assertIsNotNone(rec.launch_config)
        self.assertTrue(rec.launch_config.vm)
        self.assertTrue(rec.launch_config.modal)

    @patch(LAUNCH)
    def test_remote_cli_launch_records_features(self, mock_launch):
        mock_launch.return_value = (MagicMock(), _response("sb-cli"))

        res = self.client.post("/launch", json={"name": "demo", "t3": True, "profile": "cli-profile"})

        self.assertEqual(res.status_code, 200)
        rec = self._recorded()
        self.assertEqual((rec.sandbox_id, rec.origin, rec.profile), ("sb-cli", "cli", "cli-profile"))

    @patch(LAUNCH, side_effect=RuntimeError("boom"))
    def test_a_failed_launch_records_nothing(self, _mock_launch):
        res = self.client.post("/api/sandboxes", json={"mode": "standalone", "name": "demo"})

        self.assertEqual(res.status_code, 500)
        self.assertEqual(self.store.list_sandbox_features(), [])

    @patch(LAUNCH)
    def test_a_recording_failure_does_not_fail_a_launch_that_already_created_the_sandbox(self, mock_launch):
        mock_launch.return_value = (MagicMock(), _response())

        with patch.object(type(self.store), "record_sandbox_features", side_effect=RuntimeError("db locked")):
            res = self.client.post("/api/sandboxes", json={"mode": "standalone", "name": "demo"})

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["sandbox_id"], "sb-new")
        self.assertFalse(body["launch_config_recorded"])
        self.assertIn("could not be saved", body["launch_config_warning"])


if __name__ == "__main__":
    unittest.main()
