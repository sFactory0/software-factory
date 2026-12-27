"""Agreement and self-validation tests for the Launch Request stage table (ADR 0148, item 6)."""

from __future__ import annotations

from pathlib import Path
import tempfile
import typing
import unittest
from unittest.mock import MagicMock

import pytest

from sandbox.apps import CreateAppPayload, FactoryStateStore
from sandbox.apps._models import RESUMABLE_STEPS, STEP_DEFINITIONS, LaunchStatus
from sandbox.apps._stages import STAGES, Stage, resumable_statuses, stage, stage_follows, validate_stages
from sandbox.env_store import VaultBundle

from .test_coordinator import _FakeSandbox
from .test_launch_stages import _RecordedStages, _coordinator

pytestmark = pytest.mark.slow_sandbox


# Statuses a Launch Request holds outside the pipeline's stages: queued, ready or failed.
NON_STAGE_STATUSES = {"queued", "ready", "failed"}


class TestStageTableAgreesWithLaunchStatus(unittest.TestCase):
    def test_launch_status_stage_members_equal_the_table_statuses(self):
        stage_members = set(typing.get_args(LaunchStatus)) - NON_STAGE_STATUSES
        self.assertEqual(stage_members, {entry.status for entry in STAGES})

    def test_table_statuses_follow_the_launch_status_literal_order(self):
        table_statuses = {entry.status for entry in STAGES}
        literal_order = [status for status in typing.get_args(LaunchStatus) if status in table_statuses]
        self.assertEqual([entry.status for entry in STAGES], literal_order)


class TestDerivedFactsArePinnedByLiteral(unittest.TestCase):
    def test_resumable_steps_are_the_workspace_wait_and_thread_stages(self):
        self.assertEqual(RESUMABLE_STEPS, ("scaffolding_workspace", "waiting_t3", "starting_thread"))
        self.assertEqual(resumable_statuses(), ("scaffolding_workspace", "waiting_t3", "starting_thread"))

    def test_checklist_steps_are_the_four_operator_labels(self):
        self.assertEqual(
            STEP_DEFINITIONS,
            (
                ("launching_sandbox", "Provisioning Modal sandbox"),
                ("scaffolding_workspace", "Preparing Git workspace"),
                ("waiting_t3", "Waiting for T3 Code Server"),
                ("starting_thread", "Starting agent thread"),
            ),
        )

    def test_progress_and_resume_labels_are_pinned(self):
        self.assertEqual(stage("launching_sandbox").progress_label, "Launching new sandbox")
        self.assertEqual(stage("scaffolding_workspace").progress_label, "Preparing local Git workspace")
        self.assertEqual(stage("scaffolding_workspace").repo_progress_label, "Cloning {repo}")
        self.assertEqual(stage("waiting_t3").progress_label, "Waiting for T3 Code Server")
        self.assertEqual(stage("starting_thread").progress_label, "Starting agent thread")
        for resumable in ("scaffolding_workspace", "waiting_t3", "starting_thread"):
            self.assertEqual(stage(resumable).resume_label, "Resuming on active sandbox")
        self.assertIsNone(stage("launching_sandbox").resume_label)

    def test_stage_follows_is_true_only_for_stages_declared_after_the_anchor(self):
        self.assertTrue(stage_follows("waiting_t3", "scaffolding_workspace"))
        self.assertTrue(stage_follows("starting_thread", "scaffolding_workspace"))
        self.assertFalse(stage_follows("scaffolding_workspace", "scaffolding_workspace"))
        self.assertFalse(stage_follows("launching_sandbox", "scaffolding_workspace"))
        self.assertFalse(stage_follows(None, "scaffolding_workspace"))
        self.assertFalse(stage_follows("ready", "scaffolding_workspace"))


class TestStageTableSelfValidation(unittest.TestCase):
    def test_duplicate_status_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate launch stage status: waiting_t3"):
            validate_stages((
                Stage("waiting_t3", "A", "A", resumable=False),
                Stage("waiting_t3", "B", "B", resumable=False),
            ))

    def test_blank_label_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "blank label"):
            validate_stages((Stage("waiting_t3", "   ", "Wait", resumable=False),))
        with self.assertRaisesRegex(ValueError, "blank label"):
            validate_stages((Stage("waiting_t3", "Wait", "", resumable=False),))

    def test_resume_label_is_required_exactly_for_resumable_stages(self):
        with self.assertRaisesRegex(ValueError, "resume_label exactly when it is resumable"):
            validate_stages((Stage("waiting_t3", "Wait", "Wait", resumable=True),))
        with self.assertRaisesRegex(ValueError, "resume_label exactly when it is resumable"):
            validate_stages((Stage("waiting_t3", "Wait", "Wait", resumable=False, resume_label="Resume"),))

    def test_repo_progress_label_without_placeholder_is_rejected(self):
        with self.assertRaisesRegex(ValueError, r"no \{repo\} placeholder"):
            validate_stages((Stage("scaffolding_workspace", "Git", "Local", resumable=False, repo_progress_label="Clone it"),))

    def test_lookup_of_an_unknown_status_fails_loudly(self):
        with self.assertRaises(KeyError):
            stage("ready")


class TestProgressLabelsForRepoBackedApps(unittest.TestCase):
    def test_repo_progress_label_replaces_the_progress_label_only_for_a_repo_backed_app(self):
        scaffold = stage("scaffolding_workspace")
        self.assertEqual(scaffold.progress_label_for("acme-org/acme-api"), "Cloning acme-org/acme-api")
        self.assertEqual(scaffold.progress_label_for(None), "Preparing local Git workspace")
        self.assertEqual(scaffold.progress_label_for(""), "Preparing local Git workspace")

    def test_stages_without_a_repo_progress_label_keep_their_label_for_every_app(self):
        waiting = stage("waiting_t3")
        self.assertEqual(waiting.progress_label_for("acme-org/acme-api"), "Waiting for T3 Code Server")
        self.assertEqual(waiting.progress_label_for(None), "Waiting for T3 Code Server")


class TestRecordedLabelsAreTheTableLabels(unittest.TestCase):
    """Every label a real pipeline run records is the table's progress or resume label."""

    def _recorded_labels_match_table(self, recorded: list[tuple[str, str]], repo: str | None) -> None:
        for status, label in recorded:
            if status == "failed":
                continue
            with self.subTest(status=status, label=label):
                self.assertEqual(label, stage(status).progress_label_for(repo))

    def test_a_repo_less_run_records_each_stage_with_its_progress_label(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            recorded = _RecordedStages(store)
            coord = _coordinator(store, _FakeSandbox("sb-table-1"))
            _, req = coord.create_and_dispatch(CreateAppPayload(
                prompt="Table labels", provider="antigravity", model="gemini-helium",
            ))
            self.assertEqual(coord.execute_launch_request(req.request_id).request.status, "ready")

            self.assertEqual(len(recorded.stages), 4)
            self._recorded_labels_match_table(recorded.stages, repo=None)

    def test_a_repo_backed_run_records_the_clone_label_from_the_table(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            recorded = _RecordedStages(store)
            coord = _coordinator(
                store,
                _FakeSandbox("sb-table-2"),
                env={"GH_ORG_NAME": "acme-org", "GH_TOKEN": "ghp_tok123"},
                resolve_bundle_fn=MagicMock(
                    return_value=VaultBundle(dotenv_b64="", git_author_name="Bot", git_author_email="bot@example.com")
                ),
            )
            _, req = coord.create_and_dispatch(CreateAppPayload(
                repo="acme-api", provider="antigravity", model="gemini-helium",
            ))
            self.assertEqual(coord.execute_launch_request(req.request_id).request.status, "ready")

            self.assertEqual(len(recorded.stages), 4)
            self._recorded_labels_match_table(recorded.stages, repo="acme-org/acme-api")
            self.assertEqual(recorded.stages[1], ("scaffolding_workspace", "Cloning acme-org/acme-api"))


if __name__ == "__main__":
    unittest.main()
