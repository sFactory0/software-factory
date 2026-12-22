"""Sandbox choice for Factory App launches and the sandbox listing's features (ADR 0121)."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from sandbox.apps import CreateAppPayload, FactoryAppRecord, LaunchCoordinator, set_coordinator_factory, set_launch_dispatcher
from sandbox.apps._features import SandboxFeatures
from sandbox.apps._hosting import SandboxChoiceError
from sandbox.apps._store import get_default_store
from sandbox.web import app

from .multi_app_sandbox import MultiAppFakeSandbox

pytestmark = pytest.mark.slow_sandbox


def _record(sandbox_id: str = "sb-ext", **overrides) -> SandboxFeatures:
    base = dict(
        sandbox_id=sandbox_id, sandbox_name=f"demo-{sandbox_id}", app_name="demo", t3=True, t3_url="https://t3.example",
        vm=True, memory=1, modal=True, sops=True, t3_persist=True, browser=True, profile="alpha",
    )
    base.update(overrides)
    return SandboxFeatures(**base)


def _age(store, sandbox_id: str, seconds: int) -> None:
    """Backdates a record, standing in for an owner that crashed while booting."""
    old = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()
    record = store.get_sandbox_features(sandbox_id).model_copy(update={"updated_at": old})
    with store._tx() as conn:
        conn.execute("UPDATE sandbox_features SET data_json = ?, updated_at = ? WHERE sandbox_id = ?", (record.model_dump_json(), old, sandbox_id))


def _listing(sandbox_id: str, profile: str = "alpha") -> dict:
    return {"id": sandbox_id, "name": f"demo-{sandbox_id}", "running": True, "exit_code": None, "app_name": "demo", "profile": profile}


class _ApiCase(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"})
        env.start()
        self.addCleanup(env.stop)
        auth = base64.b64encode(b"u:p").decode("utf-8")
        self.client = TestClient(app, headers={"Authorization": f"Basic {auth}"})
        self.store = get_default_store()
        self.sandboxes = {"sb-ext": MultiAppFakeSandbox("sb-ext")}
        self.coordinator = LaunchCoordinator(store=self.store, env={}, sandbox_from_id_fn=lambda sid, **_kw: self.sandboxes[sid])
        set_coordinator_factory(lambda: self.coordinator)
        set_launch_dispatcher(lambda _request_id: None)
        self.addCleanup(set_coordinator_factory, None)
        self.addCleanup(set_launch_dispatcher, None)


class TestChoosingASandbox(_ApiCase):
    """A launch that names its sandbox is checked against the sandbox's Sandbox Features (ADR 0121).

    The Builder's POST /api/apps is retired (ADR 0239); Projects integration launches reach the same
    coordinator check in-process, so these rules are exercised on the coordinator.
    """

    def _create(self, **payload):
        return self.coordinator.create_and_dispatch(
            CreateAppPayload(**{"prompt": "Build a thing", "profile": "alpha", **payload}),
            dispatch_fn=lambda _request_id: None,
        )

    def test_a_workspace_can_be_created_on_a_sandbox_that_covers_the_selection(self):
        self.store.record_sandbox_features(_record())

        app, _ = self._create(sandbox_id="sb-ext")

        self.assertEqual(self.store.get_app(app.app_id).requested_sandbox_id, "sb-ext")

    def test_a_sandbox_without_recorded_features_is_rejected(self):
        with self.assertRaises(SandboxChoiceError) as rejected:
            self._create(sandbox_id="sb-ext")

        self.assertIn("Sandbox Features", str(rejected.exception))
        self.assertEqual(self.store.list_apps(), [])

    def test_a_sandbox_lacking_a_selected_feature_is_rejected_by_name(self):
        self.store.record_sandbox_features(_record())

        with self.assertRaises(SandboxChoiceError) as rejected:
            self._create(sandbox_id="sb-ext", react_native=True)

        self.assertIn("react_native", str(rejected.exception))

    def test_the_modal_profile_and_testing_mode_must_match(self):
        self.store.record_sandbox_features(_record())

        with self.assertRaises(SandboxChoiceError):
            self._create(sandbox_id="sb-ext", profile="beta")
        with self.assertRaises(SandboxChoiceError):
            self._create(sandbox_id="sb-ext", testing=True)

    def test_launching_new_needs_no_sandbox_id(self):
        app, _ = self._create()

        self.assertIsNone(self.store.get_app(app.app_id).requested_sandbox_id)

    def test_deleting_a_workspace_ignores_a_request_to_terminate_its_sandbox(self):
        self.store.save_app(FactoryAppRecord(app_id="app_1", slug="a", title="a", prompt="p", status="ready", sandbox_id="sb-ext"))
        terminate = MagicMock()
        coordinator = LaunchCoordinator(
            store=self.store, env={}, terminate_fn=terminate, sandbox_from_id_fn=lambda sid, **_kw: self.sandboxes[sid]
        )

        self.assertTrue(coordinator.delete_factory_app("app_1"))

        terminate.assert_not_called()


class TestSandboxListingCarriesFeatures(_ApiCase):
    def _list(self, running: list[dict]) -> list[dict]:
        with patch("sandbox.web.get_sandboxes", return_value=running):
            res = self.client.get("/api/sandboxes")
        self.assertEqual(res.status_code, 200)
        return res.json()

    def test_each_running_sandbox_lists_its_features_and_workspace_count(self):
        self.store.record_sandbox_features(_record("sb-ext"))
        self.store.save_app(FactoryAppRecord(app_id="a1", slug="a1", title="a1", prompt="p", sandbox_id="sb-ext"))
        self.store.save_app(FactoryAppRecord(app_id="a2", slug="a2", title="a2", prompt="p", sandbox_id="sb-ext"))

        listed = self._list([_listing("sb-ext"), _listing("sb-old")])

        by_id = {item["id"]: item for item in listed}
        self.assertEqual(by_id["sb-ext"]["workspace_count"], 2)
        self.assertEqual((by_id["sb-ext"]["features"]["vm"], by_id["sb-ext"]["features"]["profile"]), (True, "alpha"))
        self.assertIsNone(by_id["sb-old"]["features"])
        self.assertEqual(by_id["sb-old"]["workspace_count"], 0)

    def test_a_booting_sandbox_is_listed_with_its_queued_workspaces(self):
        self.store.begin_booting_sandbox("req_owner", _record("ignored"))
        self.store.save_app(FactoryAppRecord(
            app_id="queued", slug="q", title="q", prompt="p", requested_sandbox_id="booting-req_owner",
        ))

        listed = self._list([])

        self.assertEqual([item["id"] for item in listed], ["booting-req_owner"])
        self.assertEqual((listed[0]["booting"], listed[0]["running"], listed[0]["workspace_count"]), (True, False, 1))
        self.assertEqual(listed[0]["features"]["status"], "booting")

    def test_a_booting_sandbox_that_stopped_progressing_is_left_out(self):
        self.store.begin_booting_sandbox("req_owner", _record("ignored"))
        _age(self.store, "booting-req_owner", seconds=3600)

        self.assertEqual(self._list([]), [])


if __name__ == "__main__":
    unittest.main()
