"""Verification restart recovery: reconnect, reuse, and honest interruption states."""

from __future__ import annotations

import json
from datetime import timedelta

from issue_verification_executor_support import (
    NOW,
    READY,
    ROUND_ONE,
    FakeBaseline,
    FakeChecker,
    FakeDocker,
    Harness,
    make_session,
)
from sandbox.issue_workspace import SessionConflict, VerificationBaseline


def test_restart_mid_verification_reconnects_instead_of_recloning(tmp_path):
    harness = Harness(tmp_path)
    harness.run(ROUND_ONE)  # pauses awaiting answers, workspace now populated
    session = harness.store.get(harness.session.id)
    thread_id = session.thread_id
    harness.store.update_session(
        session.id,
        state="verifying",
        continue_pending=False,
        pending_round=None,
        remaining_seconds=None,
        deadline_at=(NOW + timedelta(minutes=5)).isoformat(),
    )

    recovered = harness.store.recover_incomplete()
    reclaimed = harness.claim_next(at=NOW + timedelta(minutes=1))
    harness.docker.control_calls.clear()
    harness.docker.assistant = json.dumps(READY)

    updates = harness.run()

    assert recovered == 1
    assert reclaimed.state == "preparing"
    assert reclaimed.remaining_seconds == 300
    assert harness.baseline.calls == 1, "recovery must not re-clone the baseline"
    assert updates["state"] == "ready"
    assert harness.store.get(session.id).thread_id == thread_id
    assert [row["payload"]["type"] for row in harness.docker.control_calls] == [
        "thread.create",
        "message.dispatch",
    ]


def test_a_recovering_verification_session_reattaches_its_own_sign_in_lease(tmp_path):
    from sandbox.apps import FactoryStateStore
    from sandbox.automation_runtime._credentials import RuntimeCredentials
    from sandbox.automations import AutomationStore
    from sandbox.issue_workspace._executor import VerificationExecutor
    from sandbox.issue_workspace._store import IssueWorkspaceStore
    from sandbox.sign_in_consumers import live_leases
    from sandbox.sign_ins import SignIns

    factory = FactoryStateStore(root_dir=tmp_path / "factory")
    signs = SignIns(factory.database)
    codex = signs.create_account("codex", "Work")["sign_ins"][0]["id"]
    attempt = signs.begin_login(codex)
    signs.publish_login(
        codex,
        attempt["id"],
        {"auth.json": b'{"tokens":{"access_token":"a","refresh_token":"r"}}'},
        "user@example.test",
        "user@example.test",
    )
    now = NOW.timestamp()
    store = IssueWorkspaceStore(
        factory.database,
        automations=AutomationStore(factory.database),
        clock=lambda: now,
    )
    session = make_session()
    session = session.model_copy(
        update={"model": session.model.model_copy(update={"sign_in_id": codex})}
    )
    store.create_or_active(session)
    claimed, fence = store.claim_queued("worker", NOW)
    docker = FakeDocker(factory.root_dir, claimed.id)
    recover_flags: list[bool | None] = []

    def credentials(*args, **kwargs):
        recover_flags.append(kwargs.get("recovering"))
        return RuntimeCredentials(*args, clock=lambda: now, **kwargs)

    executor = VerificationExecutor(
        factory,
        store,
        docker_factory=lambda _root, _id: docker,
        credentials_factory=credentials,
        checker_factory=lambda _root: FakeChecker(),
        baseline_factory=lambda _root: FakeBaseline(),
        clock=lambda: now,
        sleep=lambda _seconds: None,
    )
    docker.assistant = json.dumps(ROUND_ONE)
    executor.execute(claimed, fence=fence)
    paused = store.get(claimed.id)
    assert paused.thread_id and paused.state == "awaiting_answers"

    # A stopped worker left its own lease active: a non-recovering session waits on it.
    signs.lease(
        "codex",
        consumer_kind="automation_run",
        consumer_label="Verification",
        selection=codex,
        ttl_seconds=300,
        external_ref=claimed.id,
    )
    store.update_session(
        paused.id,
        state="verifying",
        continue_pending=False,
        pending_round=None,
        remaining_seconds=None,
        deadline_at=(NOW + timedelta(minutes=5)).isoformat(),
    )
    store.recover_incomplete()
    reclaimed, reclaim_fence = store.claim_queued(
        "worker", NOW + timedelta(minutes=1), ttl_seconds=3600
    )
    docker.control_calls.clear()
    docker.assistant = json.dumps(READY)

    updates = executor.execute(reclaimed, fence=reclaim_fence)

    assert updates["state"] == "ready"
    assert recover_flags == [False, True]
    assert live_leases(signs, consumer_kind="automation_run", external_ref=claimed.id) == []
    assert signs.eligibility("codex")[0]["eligible"] is True


def test_recovery_with_existing_workspace_reuses_the_recorded_commit(tmp_path):
    harness = Harness(tmp_path)
    workspace = harness.docker.workspace
    workspace.mkdir(parents=True)
    (workspace / "src").mkdir()
    (workspace / "src" / "app.py").write_text("def app(): pass\n")
    harness.store.update_session(
        harness.session.id,
        state="verifying",
        baseline=VerificationBaseline(
            commit="b" * 40, verified_at="2026-12-07T01:00:00Z"
        ),
        deadline_at=(NOW + timedelta(minutes=5)).isoformat(),
    )
    harness.docker.git_head = "b" * 40
    harness.store.recover_incomplete()
    harness.claim_next(at=NOW + timedelta(minutes=1))
    harness.docker.assistant = json.dumps(READY)

    updates = harness.run()

    assert updates["state"] == "ready"
    assert harness.baseline.calls == 0
    assert harness.docker.stage_calls[0][:3] == ["git", "-C", "/workspace"]
    assert any(
        row[:2] == ["repo-bootstrap", "--directory"]
        for row in harness.docker.stage_calls
    )


def test_unverifiable_interrupted_workspace_pauses_honestly(tmp_path):
    harness = Harness(tmp_path)
    workspace = harness.docker.workspace
    workspace.mkdir(parents=True)
    (workspace / "leftover.txt").write_text("partial\n")
    harness.store.update_session(
        harness.session.id,
        state="verifying",
        baseline=VerificationBaseline(
            commit="b" * 40, verified_at="2026-12-07T01:00:00Z"
        ),
        deadline_at=(NOW + timedelta(minutes=5)).isoformat(),
    )
    harness.store.recover_incomplete()
    harness.claim_next(at=NOW + timedelta(minutes=1))

    updates = harness.run()

    session = harness.store.get(harness.session.id)
    assert updates["state"] == "needs_decision"
    assert session.findings is None
    assert "workspace" in session.error.lower()
    assert harness.baseline.calls == 0
    assert harness.docker.started is False


def test_missing_saved_workspace_pauses_honestly_instead_of_using_an_empty_checkout(
    tmp_path,
):
    import shutil

    harness = Harness(tmp_path)
    harness.run(ROUND_ONE)
    for child in harness.docker.workspace.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    harness.store.update_session(
        harness.session.id,
        state="verifying",
        continue_pending=True,
        pending_round=1,
        deadline_at=(NOW + timedelta(minutes=5)).isoformat(),
    )
    harness.store.recover_incomplete()
    harness.claim_next(at=NOW + timedelta(minutes=1))
    harness.docker.control_calls.clear()

    updates = harness.run(READY)

    session = harness.store.get(harness.session.id)
    assert updates["state"] == "needs_decision"
    assert session.findings.summary == ROUND_ONE["summary"]
    assert "workspace" in session.error.lower()
    assert harness.docker.control_calls == []
    assert harness.baseline.calls == 1


def test_bootstrap_failure_is_a_preparation_error(tmp_path):
    harness = Harness(tmp_path)
    harness.docker.stage_returncode = 1

    updates = harness.run(READY)

    session = harness.store.get(harness.session.id)
    assert updates["state"] == "failed"
    assert session.failure_stage == "preparation"
    assert "Repository dependency preparation failed" in session.error
    assert harness.docker.started is False


def test_same_fence_is_required_for_continuation_writes(tmp_path):
    harness = Harness(tmp_path)
    harness.run(ROUND_ONE)
    harness.store.submit_answers(
        harness.session.id, 1, [{"question_id": "r1-1", "mode": "yes"}]
    )
    harness.claim_next(at=NOW + timedelta(minutes=2))
    harness.store.update_session(
        harness.session.id, state="queued", continue_pending=True, pending_round=1
    )

    # Another worker taking a newer fence invalidates this worker's continuation.
    harness.store.release(harness.session.id, harness.fence)
    newer = harness.automations.claim_host_lease(
        "another", "another", (NOW + timedelta(minutes=3)).timestamp()
    )
    assert newer is not None
    try:
        harness.executor.execute(harness.session, fence=harness.fence)
    except SessionConflict:
        pass
    else:
        raise AssertionError("a fenced continuation must not write")
