"""Pins the Launch Request stage order, recorded labels and resume decisions of the Builder pipeline.

These tests describe today's behavior. The stage table in `apps/_stages.py` must
reproduce every assertion here without a change.
"""

from __future__ import annotations

from pathlib import Path
import tempfile
import typing
import unittest
from unittest.mock import MagicMock

import pytest

from sandbox.apps import CreateAppPayload, FactoryStateStore, LaunchCoordinator
from sandbox.apps._models import LaunchStatus
from sandbox.core import LaunchResponse
from sandbox.env_store import VaultBundle

from .test_coordinator import _FakeSandbox

pytestmark = pytest.mark.slow_sandbox


# Statuses that are not pipeline stages: a request is queued, then ready or failed.
TERMINAL_OR_QUEUED = {"queued", "ready", "failed"}


class _RecordedStages:
    """Keeps every (status, label) the store records for Launch Requests, in order."""

    def __init__(self, store: FactoryStateStore) -> None:
        self.stages: list[tuple[str, str]] = []
        original = store.record_launch_stage

        def _record(request_id, status, label, **details):
            self.stages.append((status, label))
            return original(request_id, status, label, **details)

        store.record_launch_stage = _record


def _coordinator(store: FactoryStateStore, sandbox: _FakeSandbox, *, env=None, **extra) -> LaunchCoordinator:
    launch_resp = LaunchResponse(
        sandbox_id=sandbox.object_id,
        app_name="stage-app",
        sandbox_name="stage-app-1234",
        t3_url="https://ta-stage-3775.w.modal.host",
        t3_port=3775,
    )
    return LaunchCoordinator(
        store=store,
        launch_fn=MagicMock(return_value=(sandbox, launch_resp)),
        env=env if env is not None else {},
        **extra,
    )


class TestLaunchStageSequence(unittest.TestCase):
    def test_successful_launch_records_each_stage_once_in_order_with_its_label(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            recorded = _RecordedStages(store)
            coord = _coordinator(store, _FakeSandbox("sb-order"))

            _, req = coord.create_and_dispatch(CreateAppPayload(
                prompt="Stage order", provider="antigravity", model="gemini-helium",
            ))
            res = coord.execute_launch_request(req.request_id)

            self.assertEqual(res.request.status, "ready")
            self.assertEqual(
                recorded.stages,
                [
                    ("launching_sandbox", "Launching new sandbox"),
                    ("scaffolding_workspace", "Preparing local Git workspace"),
                    ("waiting_t3", "Waiting for T3 Code Server"),
                    ("starting_thread", "Starting agent thread"),
                ],
            )

    def test_repo_backed_launch_labels_the_scaffolding_stage_with_the_clone(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            recorded = _RecordedStages(store)
            coord = _coordinator(
                store,
                _FakeSandbox("sb-repo"),
                env={"GH_ORG_NAME": "acme-org", "GH_TOKEN": "ghp_tok123"},
                resolve_bundle_fn=MagicMock(
                    return_value=VaultBundle(dotenv_b64="", git_author_name="Bot", git_author_email="bot@example.com")
                ),
            )

            _, req = coord.create_and_dispatch(CreateAppPayload(
                repo="acme-api", provider="antigravity", model="gemini-helium",
            ))
            res = coord.execute_launch_request(req.request_id)

            self.assertEqual(res.request.status, "ready")
            self.assertEqual(recorded.stages[1], ("scaffolding_workspace", "Cloning acme-org/acme-api"))
            self.assertEqual(
                [status for status, _ in recorded.stages],
                ["launching_sandbox", "scaffolding_workspace", "waiting_t3", "starting_thread"],
            )

    def test_post_boot_failure_records_the_failed_stage_then_retry_resumes_at_the_thread(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            recorded = _RecordedStages(store)
            fake_sb = _FakeSandbox("sb-resume", running=True, fail_cmd="t3 thread start")
            mock_terminate = MagicMock(return_value={"id": "sb-resume", "status": "terminated"})
            coord = _coordinator(
                store,
                fake_sb,
                terminate_fn=mock_terminate,
                sandbox_from_id_fn=MagicMock(return_value=fake_sb),
            )

            app, req = coord.create_and_dispatch(CreateAppPayload(
                prompt="Resume stages", provider="antigravity", model="gemini-helium",
            ))
            failed = coord.execute_launch_request(req.request_id)
            self.assertEqual(failed.request.status, "failed")
            self.assertEqual(
                recorded.stages,
                [
                    ("launching_sandbox", "Launching new sandbox"),
                    ("scaffolding_workspace", "Preparing local Git workspace"),
                    ("waiting_t3", "Waiting for T3 Code Server"),
                    ("starting_thread", "Starting agent thread"),
                    ("failed", "Launch failed"),
                ],
            )
            self.assertEqual(failed.app.failed_step, "starting_thread")

            fake_sb.fail_cmd = None
            recorded.stages.clear()
            _, retry_req = coord.relaunch_factory_app(app.app_id, resume=True)
            retried = coord.execute_launch_request(retry_req.request_id)

            self.assertEqual(retried.request.status, "ready")
            # Scaffolding and T3 wait are skipped on resume; the thread stage restarts under the resume label.
            self.assertEqual(
                recorded.stages,
                [
                    ("starting_thread", "Resuming on active sandbox"),
                    ("starting_thread", "Starting agent thread"),
                ],
            )


class TestResumeDecisionPerStatus(unittest.TestCase):
    def test_launch_status_members_are_pinned_in_order(self):
        self.assertEqual(
            typing.get_args(LaunchStatus),
            (
                "queued",
                "launching_sandbox",
                "scaffolding_workspace",
                "waiting_t3",
                "starting_thread",
                "ready",
                "failed",
            ),
        )
        self.assertTrue(TERMINAL_OR_QUEUED.issubset(typing.get_args(LaunchStatus)))


if __name__ == "__main__":
    unittest.main()
