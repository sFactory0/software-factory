"""The Builder hosts each Builder Workspace in a sandbox the operator selects or launches (ADR 0121)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import MagicMock

import pytest

from sandbox.apps import DEFAULT_APP_BASE_PORT, CreateAppPayload, FactoryStateStore, LaunchCoordinator
from sandbox.apps._features import SandboxFeatures
from sandbox.core import LaunchResponse

from .multi_app_sandbox import MultiAppFakeSandbox

pytestmark = pytest.mark.slow_sandbox


def _response(sandbox_id: str = "sb-1") -> LaunchResponse:
    return LaunchResponse(
        sandbox_id=sandbox_id, app_name="builder-sandbox", sandbox_name=f"builder-sandbox-{sandbox_id}",
        t3_url=f"https://{sandbox_id}-3775.w.modal.host",
    )


def _elsewhere(sandbox_id: str = "sb-ext", **overrides) -> SandboxFeatures:
    """A sandbox launched outside the Builder that covers the Builder's default selection."""
    base = dict(
        sandbox_id=sandbox_id, sandbox_name=f"demo-{sandbox_id}", app_name="demo", origin="sandboxes", t3=True,
        t3_url=f"https://{sandbox_id}-3775.w.modal.host", vm=True, memory=1, modal=True, sops=True, t3_persist=True,
        browser=True,
    )
    base.update(overrides)
    return SandboxFeatures(**base)


class _Fixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = FactoryStateStore(root_dir=Path(self._tmp.name))
        self.sandboxes: dict[str, MultiAppFakeSandbox] = {}
        self.terminate = MagicMock()
        self.launch = MagicMock(side_effect=self._launch)

    def _launch(self, req, *, log_cb=None):
        sandbox = self.sandboxes.setdefault("sb-1", MultiAppFakeSandbox("sb-1"))
        return sandbox, _response("sb-1")

    def coordinator(self, **kwargs) -> LaunchCoordinator:
        return LaunchCoordinator(
            store=self.store, launch_fn=self.launch, terminate_fn=self.terminate, env={},
            sandbox_from_id_fn=lambda sid, **_kw: self.sandboxes[sid],
            sandbox_wait_timeout_secs=10.0, sandbox_poll_interval_secs=0.02, **kwargs,
        )

    def run_prompt(self, coord: LaunchCoordinator, **payload):
        _, launch = coord.create_and_dispatch(CreateAppPayload(**payload))
        return coord.execute_launch_request(launch.request_id)


class TestLaunchNewSandbox(_Fixture):
    def test_launch_new_boots_the_builder_sandbox_and_records_its_features(self):
        coord = self.coordinator()

        result = self.run_prompt(coord, prompt="First app")

        self.assertEqual(result.request.status, "ready")
        self.assertEqual(self.launch.call_args.args[0].name, "builder-sandbox")
        self.assertEqual((result.app.sandbox_id, result.app.dev_port), ("sb-1", DEFAULT_APP_BASE_PORT))
        record = self.store.get_sandbox_features("sb-1")
        self.assertEqual((record.origin, record.status, record.vm, record.modal, record.t3), ("builder", "ready", True, True, True))
        self.assertEqual([item.sandbox_id for item in self.store.list_sandbox_features()], ["sb-1"])

    def test_a_second_prompt_attaches_to_the_chosen_sandbox_with_its_own_port_and_thread(self):
        coord = self.coordinator()
        first = self.run_prompt(coord, prompt="First app")

        second = self.run_prompt(coord, prompt="Second app", sandbox_id=first.app.sandbox_id)

        self.assertEqual(self.launch.call_count, 1)
        self.assertEqual((second.app.sandbox_id, second.app.dev_port, second.app.thread_id), ("sb-1", 3002, "thread:2"))
        self.assertEqual(second.app.requested_sandbox_id, "sb-1")

    def test_a_launch_that_boots_without_t3_is_terminated_and_never_offered(self):
        self.launch.side_effect = lambda req, *, log_cb=None: (
            MultiAppFakeSandbox("sb-1"), LaunchResponse(sandbox_id="sb-1", app_name="builder-sandbox", sandbox_name="x"),
        )
        coord = self.coordinator()

        result = self.run_prompt(coord, prompt="No T3")

        self.assertEqual(result.request.status, "failed")
        self.terminate.assert_called_once()
        self.assertEqual(self.store.list_sandbox_features(), [])


class TestAttachToExistingSandbox(_Fixture):
    def test_attaches_to_a_sandbox_launched_elsewhere_without_booting_one(self):
        self.sandboxes["sb-ext"] = MultiAppFakeSandbox("sb-ext")
        self.store.record_sandbox_features(_elsewhere())
        coord = self.coordinator()

        result = self.run_prompt(coord, prompt="Use the one I have", sandbox_id="sb-ext")

        self.assertEqual(result.request.status, "ready")
        self.launch.assert_not_called()
        self.assertEqual((result.app.sandbox_id, result.app.t3_url), ("sb-ext", "https://sb-ext-3775.w.modal.host"))
        self.assertEqual(result.app.requested_sandbox_id, "sb-ext")

    def test_a_sandbox_whose_record_disappears_before_launch_fails_the_launch(self):
        self.sandboxes["sb-ext"] = MultiAppFakeSandbox("sb-ext")
        self.store.record_sandbox_features(_elsewhere())
        coord = self.coordinator()
        _, launch = coord.create_and_dispatch(CreateAppPayload(prompt="Racing", sandbox_id="sb-ext"))
        self.store.delete_apps_for_sandbox("sb-ext")  # the sandbox was terminated meanwhile

        result = coord.execute_launch_request(launch.request_id)

        self.assertEqual(result.request.status, "failed")
        self.assertIn("Sandbox Features", result.app.last_error)
        self.launch.assert_not_called()

    def test_a_sandbox_that_stopped_fails_the_launch_without_booting_another(self):
        self.sandboxes["sb-ext"] = MultiAppFakeSandbox("sb-ext", running=False)
        self.store.record_sandbox_features(_elsewhere())
        coord = self.coordinator()

        result = self.run_prompt(coord, prompt="Too late", sandbox_id="sb-ext")

        self.assertEqual(result.request.status, "failed")
        self.assertIn("no longer running", result.app.last_error)
        self.launch.assert_not_called()

    def test_a_dev_port_already_listening_inside_the_sandbox_is_skipped(self):
        self.sandboxes["sb-ext"] = MultiAppFakeSandbox("sb-ext", busy_ports=(3001, 3002))
        self.store.record_sandbox_features(_elsewhere())
        coord = self.coordinator()

        result = self.run_prompt(coord, prompt="Busy ports", sandbox_id="sb-ext")

        self.assertEqual(result.app.dev_port, 3003)


class TestQueueBehindBootingSandbox(_Fixture):
    def _slow_boot(self, entered: threading.Event, release: threading.Event, *, fail: bool = False):
        def launch(req, *, log_cb=None):
            entered.set()
            release.wait(timeout=5.0)
            if fail:
                raise RuntimeError("Modal container boot transient error")
            return self._launch(req)
        return launch

    def test_a_second_prompt_queues_behind_the_booting_sandbox_instead_of_booting_another(self):
        entered, release = threading.Event(), threading.Event()
        self.launch.side_effect = self._slow_boot(entered, release)
        coord = self.coordinator()
        _, req1 = coord.create_and_dispatch(CreateAppPayload(prompt="App One"))

        with ThreadPoolExecutor(max_workers=2) as pool:
            fut1 = pool.submit(coord.execute_launch_request, req1.request_id)
            self.assertTrue(entered.wait(timeout=3.0))
            booting = [item for item in self.store.list_sandbox_features() if item.status == "booting"]
            self.assertEqual([item.sandbox_id for item in booting], [f"booting-{req1.request_id}"])
            _, req2 = coord.create_and_dispatch(CreateAppPayload(prompt="App Two", sandbox_id=booting[0].sandbox_id))
            fut2 = pool.submit(coord.execute_launch_request, req2.request_id)
            threading.Timer(0.15, release.set).start()
            res1, res2 = fut1.result(timeout=10.0), fut2.result(timeout=10.0)

        self.assertEqual(self.launch.call_count, 1)
        self.assertEqual((res1.request.status, res2.request.status), ("ready", "ready"))
        self.assertEqual((res1.app.sandbox_id, res2.app.sandbox_id), ("sb-1", "sb-1"))
        self.assertEqual({res1.app.dev_port, res2.app.dev_port}, {3001, 3002})
        self.assertEqual([item.status for item in self.store.list_sandbox_features()], ["ready"])

    def test_a_failed_boot_fails_the_queued_prompt_instead_of_booting_another(self):
        entered, release = threading.Event(), threading.Event()
        self.launch.side_effect = self._slow_boot(entered, release, fail=True)
        coord = self.coordinator()
        _, req1 = coord.create_and_dispatch(CreateAppPayload(prompt="Flaky One"))

        with ThreadPoolExecutor(max_workers=2) as pool:
            fut1 = pool.submit(coord.execute_launch_request, req1.request_id)
            self.assertTrue(entered.wait(timeout=3.0))
            _, req2 = coord.create_and_dispatch(CreateAppPayload(prompt="Queued Two", sandbox_id=f"booting-{req1.request_id}"))
            fut2 = pool.submit(coord.execute_launch_request, req2.request_id)
            threading.Timer(0.1, release.set).start()
            res1, res2 = fut1.result(timeout=10.0), fut2.result(timeout=10.0)

        self.assertEqual((res1.request.status, res2.request.status), ("failed", "failed"))
        self.assertIn("failed to boot", res2.app.last_error)
        self.assertEqual(self.launch.call_count, 1)
        self.assertEqual(self.store.list_sandbox_features(), [])


class TestWorkspaceLifecycle(_Fixture):
    def test_deleting_a_workspace_never_terminates_its_sandbox_or_deletes_its_directory(self):
        coord = self.coordinator()
        keep = self.run_prompt(coord, prompt="Keep me")
        gone = self.run_prompt(coord, prompt="Delete me", sandbox_id="sb-1")

        self.assertTrue(coord.delete_factory_app(gone.app.app_id))

        self.terminate.assert_not_called()
        self.assertTrue(self.sandboxes["sb-1"].running)
        commands = [" ".join(cmd) for cmd, _ in self.sandboxes["sb-1"].calls]
        self.assertFalse(any("t3 project remove" in cmd or cmd.startswith("rm ") for cmd in commands))
        self.assertIsNone(self.store.get_app(gone.app.app_id))
        self.assertIsNotNone(self.store.get_app(keep.app.app_id))

    def test_relaunch_repeats_the_choice_and_stays_on_the_same_sandbox(self):
        coord = self.coordinator()
        first = self.run_prompt(coord, prompt="Keep me")
        self.run_prompt(coord, prompt="Sibling", sandbox_id="sb-1")

        _, relaunch = coord.relaunch_factory_app(first.app.app_id, resume=False)
        result = coord.execute_launch_request(relaunch.request_id)

        self.assertEqual(self.launch.call_count, 1)
        self.assertEqual((result.request.status, result.app.sandbox_id, result.app.dev_port), ("ready", "sb-1", 3003))

    def test_relaunch_after_a_boot_that_never_produced_a_sandbox_boots_a_new_one(self):
        self.launch.side_effect = [RuntimeError("Modal capacity"), self._launch(None)]
        coord = self.coordinator()
        failed = self.run_prompt(coord, prompt="Unlucky")
        self.assertEqual(failed.request.status, "failed")

        _, relaunch = coord.relaunch_factory_app(failed.app.app_id, resume=False)
        result = coord.execute_launch_request(relaunch.request_id)

        self.assertEqual((result.request.status, result.app.sandbox_id), ("ready", "sb-1"))
        self.assertEqual(self.launch.call_count, 2)

    def test_relaunch_never_repicks_when_its_sandbox_is_gone(self):
        coord = self.coordinator()
        first = self.run_prompt(coord, prompt="Orphaned")
        del self.sandboxes["sb-1"]

        _, relaunch = coord.relaunch_factory_app(first.app.app_id, resume=False)
        result = coord.execute_launch_request(relaunch.request_id)

        self.assertEqual(result.request.status, "failed")
        self.assertIn("no longer running", result.app.last_error)
        self.assertEqual(self.launch.call_count, 1)


if __name__ == "__main__":
    unittest.main()
