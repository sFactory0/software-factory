"""The one Automation Run lifecycle table and every set derived from it (ADR 0148)."""

import json
from pathlib import Path
from typing import get_args

import pytest

from sandbox.automations import (
    AutomationService,
    AutomationStore,
    IssueSnapshot,
    Readiness,
    Task,
)
from sandbox.automations._models import (
    ACTIVE_STATUS_ORDER,
    ACTIVE_STATUSES,
    RESUMABLE_STATUSES,
    RUN_LIFECYCLE,
    SESSION_STATE_BY_RUN_STATUS,
    TERMINAL_STATUSES,
    WORKER_SLOT_STATUSES,
    RunStatus,
)
from sandbox.issue_workspace._implementation_progress import session_state_for_run
from sandbox.issue_workspace._models import VerificationState
from sandbox.issue_workspace._store import BLOCKING_STATES

pytestmark = pytest.mark.slow_sandbox


ACTIVE = {
    "queued",
    "preparing",
    "running",
    "checking",
    "publishing",
    "awaiting_input",
    "cancel_requested",
}
ACTIVE_ORDER = (
    "queued",
    "preparing",
    "running",
    "checking",
    "publishing",
    "awaiting_input",
    "cancel_requested",
)
TERMINAL = {
    "completed",
    "no_change",
    "needs_decision",
    "quota_blocked",
    "failed",
    "timed_out",
    "cancelled",
    "interrupted",
    "missed",
    "skipped",
    "needs_verification",
    "partial",
}
RESUMABLE = {
    "partial",
    "quota_blocked",
    "interrupted",
    "failed",
    "timed_out",
    "needs_verification",
}
WORKER_SLOT = {
    "preparing",
    "running",
    "checking",
    "publishing",
    "cancel_requested",
}
SESSION_STATE = {
    "queued": "implementing",
    "preparing": "implementing",
    "running": "implementing",
    "awaiting_input": "implementing",
    "cancel_requested": "implementing",
    "checking": "checking",
    "publishing": "publishing",
    "completed": "completed",
    "no_change": "completed",
    "partial": "partial",
    "cancelled": "cancelled",
    "needs_decision": "needs_decision",
    "quota_blocked": "quota_blocked",
    "failed": "failed",
    "timed_out": "failed",
    "interrupted": "failed",
    "missed": "failed",
    "skipped": "failed",
    "needs_verification": "failed",
}
BLOCKING = (
    "queued",
    "preparing",
    "verifying",
    "awaiting_answers",
    "implementing",
    "checking",
    "publishing",
)


def _task() -> Task:
    return Task(id="task", name="Nightly", repo="acme/widgets")


def _issue() -> IssueSnapshot:
    return IssueSnapshot(
        repo="acme/widgets",
        number=17,
        title="Add a feature",
        body="Full issue body",
        url="https://github.com/acme/widgets/issues/17",
        updated_at="2026-01-01T00:00:00Z",
        fingerprint="spec-a",
    )


def test_lifecycle_classifies_every_run_status_exactly_once():
    statuses = [row.status for row in RUN_LIFECYCLE]

    assert len(statuses) == len(set(statuses))
    assert set(statuses) == set(get_args(RunStatus))
    assert all(row.active != row.terminal for row in RUN_LIFECYCLE)
    assert all(not row.worker_slot or row.active for row in RUN_LIFECYCLE)
    assert all(not row.resumable or row.terminal for row in RUN_LIFECYCLE)


def test_every_derived_python_set_matches_the_previous_declaration():
    assert ACTIVE_STATUSES == ACTIVE
    assert ACTIVE_STATUS_ORDER == ACTIVE_ORDER
    assert TERMINAL_STATUSES == TERMINAL
    assert RESUMABLE_STATUSES == RESUMABLE
    assert WORKER_SLOT_STATUSES == WORKER_SLOT
    assert SESSION_STATE_BY_RUN_STATUS == SESSION_STATE


def test_worker_and_verification_sets_follow_the_lifecycle_table():
    assert BLOCKING_STATES == BLOCKING
    assert set(SESSION_STATE.values()) <= set(get_args(VerificationState))


@pytest.mark.parametrize("status", sorted(SESSION_STATE))
def test_session_state_for_run_keeps_its_durable_mapping(status):
    assert session_state_for_run(status) == SESSION_STATE[status]


def test_session_state_for_run_fails_closed_for_an_unknown_status():
    assert session_state_for_run("not-a-run-status") == "failed"


@pytest.mark.parametrize("status", sorted(ACTIVE))
def test_each_active_status_blocks_a_duplicate_issue_run(tmp_path, status):
    store = AutomationStore(tmp_path / "factory.db")
    first, _, _ = store.claim_issue_run(_task(), _issue())
    store.update_run(first.id, status=status)

    current, _ = store.issue_run_state("acme/widgets", 17)
    duplicate, existing, _ = store.claim_issue_run(_task(), _issue())

    assert current.id == first.id
    assert duplicate is None and existing.id == first.id


@pytest.mark.parametrize("status", sorted(TERMINAL))
def test_each_terminal_status_allows_a_new_issue_run(tmp_path, status):
    store = AutomationStore(tmp_path / "factory.db")
    first, _, _ = store.claim_issue_run(_task(), _issue())
    store.update_run(first.id, status=status)

    assert store.issue_run_state("acme/widgets", 17) == (None, None)
    second, existing, proposal = store.claim_issue_run(_task(), _issue())

    assert second is not None and existing is None and proposal is None


@pytest.mark.parametrize("status", sorted(ACTIVE))
def test_cancel_keeps_its_transition_for_each_active_status(tmp_path, status):
    store = AutomationStore(tmp_path / "factory.db")
    service = AutomationService(store, sign_in_ready=lambda *_: True)
    run = store.create_run(_task(), "manual")
    store.update_run(run.id, status=status)

    cancelled = service.cancel(run.id)

    expected = (
        "cancelled" if status in {"queued", "awaiting_input"} else "cancel_requested"
    )
    assert cancelled.status == expected


@pytest.mark.parametrize("status", sorted(TERMINAL))
def test_cancel_never_changes_a_terminal_run(tmp_path, status):
    store = AutomationStore(tmp_path / "factory.db")
    service = AutomationService(store, sign_in_ready=lambda *_: True)
    run = store.create_run(_task(), "manual")
    store.update_run(run.id, status=status)

    assert service.cancel(run.id).status == status


@pytest.mark.parametrize("status", sorted(RESUMABLE))
def test_resume_creates_a_continuation_for_each_resumable_status(tmp_path, status):
    from sandbox.automations._recovery import RecoveryInspection

    store = AutomationStore(tmp_path / "factory.db")
    service = AutomationService(
        store,
        sign_in_ready=lambda *_: True,
        recovery_verifier=lambda _run: RecoveryInspection(True, True, True),
    )
    run = store.create_run(_task(), "manual")
    store.update_run(run.id, status=status, base_commit="a" * 40)

    resumed = service.resume(run.id)

    assert resumed.resume_of == run.id and resumed.id != run.id


@pytest.mark.parametrize("status", sorted(set(get_args(RunStatus)) - RESUMABLE))
def test_resume_rejects_every_non_resumable_status(tmp_path, status):
    store = AutomationStore(tmp_path / "factory.db")
    service = AutomationService(store, sign_in_ready=lambda *_: True)
    run = store.create_run(_task(), "manual")
    store.update_run(run.id, status=status, base_commit="a" * 40)

    with pytest.raises(ValueError, match="cannot be resumed"):
        service.resume(run.id)


def test_automation_list_returns_every_active_run_beyond_recent_history(tmp_path):
    store = AutomationStore(tmp_path / "factory.db")
    service = AutomationService(store, sign_in_ready=lambda *_: True)
    task = store.create_task(
        _task().model_copy(
            update={
                "readiness": Readiness(ready=True, detail="checked"),
                "image_digest": "sha256:abc",
            }
        )
    )
    for status in sorted(ACTIVE):
        run = store.create_run(task, "manual")
        store.update_run(run.id, status=status)
    for _ in range(101):
        store.update_run(store.create_run(task, "manual").id, status="no_change")

    listed = {run["status"] for run in service.list()["runs"]}

    assert ACTIVE <= listed


def test_dashboard_projection_is_generated_from_the_declared_lifecycle(tmp_path):
    from sandbox.automations.__main__ import main
    from sandbox.automations._lifecycle import (
        DASHBOARD_LIFECYCLE_REL_PATH,
        check_dashboard_lifecycle,
        lifecycle_manifest,
        render_lifecycle_json,
        write_dashboard_lifecycle,
    )

    repo_root = Path(__file__).resolve().parents[2]
    assert check_dashboard_lifecycle(repo_root) is None
    assert main(["--check"], root=repo_root) == 0
    assert (
        json.loads(
            (repo_root / DASHBOARD_LIFECYCLE_REL_PATH).read_text(encoding="utf-8")
        )
        == lifecycle_manifest()
    )

    missing = check_dashboard_lifecycle(tmp_path)
    assert missing is not None and "missing-file" in missing
    assert write_dashboard_lifecycle(tmp_path) is True
    assert write_dashboard_lifecycle(tmp_path) is False
    stale = tmp_path / DASHBOARD_LIFECYCLE_REL_PATH
    stale.write_text("[]\n", encoding="utf-8")
    drift = check_dashboard_lifecycle(tmp_path)
    assert drift is not None and "stale" in drift
    assert render_lifecycle_json().endswith("\n")
