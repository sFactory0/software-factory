"""Selected Sign-in accounts at the launch seam (ADR 0214).

A selected account that cannot be leased refuses the launch: HTTP 409 with a structured body, and no sandbox exists.
An invalid selection is HTTP 400 with its message, like any other invalid launch option. Every launch route carries
the list form of ``sign_ins`` to the launcher unchanged.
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

from sandbox import _outcomes
from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.sign_ins import SelectedAccountUnavailable, validate_selections
from sandbox.web import app

pytestmark = pytest.mark.slow_sandbox


LAUNCH = "sandbox.launcher.launch_sandbox"


def _unavailable() -> SelectedAccountUnavailable:
    return SelectedAccountUnavailable("codex", "ca-work", "Work", "all_in_use")


class TestSelectedAccountOutcome(unittest.TestCase):
    @patch(LAUNCH)
    def test_an_unleasable_selected_account_is_a_409_with_the_structured_body(self, mock_launch):
        exc = _unavailable()
        mock_launch.side_effect = exc

        with self.assertRaises(HTTPException) as caught:
            _outcomes.launch(LaunchRequest(name="demo", sign_ins={"codex": ["ca-personal", "ca-work"]}))

        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(caught.exception.detail, {
            "code": "sign_in_unavailable",
            "message": str(exc),
            "provider": "codex",
            "account_id": "ca-work",
            "account_name": "Work",
            "reason": "all_in_use",
        })

    @patch(LAUNCH)
    def test_an_invalid_selection_is_a_400_with_the_message_the_store_gives(self, mock_launch):
        with self.assertRaises(ValueError) as refused:
            validate_selections({"codex": []})
        mock_launch.side_effect = refused.exception

        with self.assertRaises(HTTPException) as caught:
            _outcomes.launch(LaunchRequest(name="demo", sign_ins={"codex": []}))

        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(caught.exception.detail, str(refused.exception))
        self.assertIsInstance(caught.exception.detail, str)


class TestSelectedAccountRoutes(unittest.TestCase):
    """The launch routes return the same 409 body; the stream carries it in its error event."""

    def setUp(self):
        self.env_patcher = patch.dict(os.environ, {"WEB_UI_USERNAME": "testadmin", "WEB_UI_PASSWORD": "testpassword"})
        self.env_patcher.start()
        auth = base64.b64encode(b"testadmin:testpassword").decode("utf-8")
        self.client = TestClient(app, headers={"Authorization": f"Basic {auth}"})

    def tearDown(self):
        self.env_patcher.stop()

    @patch(LAUNCH)
    def test_the_fresh_launch_route_answers_409_with_the_structured_body(self, mock_launch):
        mock_launch.side_effect = _unavailable()

        res = self.client.post("/api/sandboxes", json={
            "mode": "standalone", "name": "demo", "t3_connect": False,
            "sign_ins": {"codex": ["ca-personal", "ca-work"]},
        })

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["detail"]["code"], "sign_in_unavailable")
        self.assertEqual(res.json()["detail"]["account_id"], "ca-work")

    @patch(LAUNCH)
    def test_the_stream_reports_the_unleasable_account_as_an_error_event_with_the_same_body(self, mock_launch):
        mock_launch.side_effect = _unavailable()

        res = self.client.post("/api/sandboxes/stream", json={
            "mode": "standalone", "name": "demo", "t3_connect": False, "sign_ins": {"codex": ["ca-work"]},
        })

        events = [json.loads(line[6:]) for line in res.text.split("\n") if line.startswith("data: ")]
        error = next(event for event in events if event["type"] == "error")
        self.assertEqual(error["detail"]["code"], "sign_in_unavailable")

    @patch(LAUNCH)
    def test_the_fresh_launch_route_hands_several_accounts_to_the_launcher_unchanged(self, mock_launch):
        mock_launch.return_value = (MagicMock(), LaunchResponse(sandbox_id="sb-1", app_name="demo", sandbox_name="demo-1"))

        res = self.client.post("/api/sandboxes", json={
            "mode": "standalone", "name": "demo", "t3_connect": False,
            "sign_ins": {"codex": ["ca-personal", "ca-work"], "antigravity": "none", "opencode": "automatic"},
        })

        self.assertEqual(res.status_code, 200)
        self.assertEqual(mock_launch.call_args.args[0].sign_ins, {
            "codex": ["ca-personal", "ca-work"], "antigravity": "none", "opencode": "automatic",
        })


class TestSignInRequestTypes(unittest.TestCase):
    def test_a_launch_request_takes_automatic_none_a_sign_in_id_or_several_accounts_per_provider(self):
        req = LaunchRequest(name="demo", sign_ins={
            "codex": "automatic", "claude": "sign-in-1", "antigravity": "none", "opencode": ["a", "b"],
        })

        self.assertEqual(req.sign_ins, {
            "codex": "automatic", "claude": "sign-in-1", "antigravity": "none", "opencode": ["a", "b"],
        })
