"""Characterization of the stores that share factory.db: schema, rollback, contention, privacy."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import stat
from threading import Barrier
import uuid

import pytest

from sandbox.apps import FactoryAppRecord, FactoryStateStore
from sandbox.apps._github_repos import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.automation_runtime._checks import RuntimeCheckQueue
from sandbox.automations import (
    AutomationConflict,
    AutomationStore,
    ModelSelection,
    Task,
)
from sandbox.sign_ins import SignIns
from sandbox.issue_workspace import (
    IssueVersion,
    SessionConflict,
    SessionNotFound,
    VerificationQuestion,
    VerificationRound,
    VerificationSession,
    IssueWorkspaceStore,
)

QUEUED_DETAIL = "Runtime check queued on Factory Host"


def _session(state="queued"):
    return VerificationSession(
        id=uuid.uuid4().hex,
        repo="acme/widgets",
        number=9,
        state=state,
        issue_version=IssueVersion(
            title="Verify",
            body="Body",
            fingerprint="fingerprint",
            updated_at="2026-12-07T00:00:00Z",
        ),
        model=ModelSelection(
            provider="codex", sign_in_id="fixture", model="verification"
        ),
    )


def _task(**updates):
    return Task(id="task-1", name="Nightly", repo="acme/widgets", **updates)


def _all_stores(path: Path):
    factory = FactoryStateStore(db_path=path)
    automations = AutomationStore(path)
    workspace = IssueWorkspaceStore(path, automations=automations)
    signins = SignIns(str(path))
    checks = RuntimeCheckQueue(path)
    return factory, automations, workspace, signins, checks


def _tables(path: Path) -> set[str]:
    with sqlite3.connect(path) as connection:
        return {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }


def _mode(path: Path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


def test_every_store_reads_the_same_wal_database_and_tables(tmp_path):
    path = tmp_path / "factory.db"
    factory, automations, workspace, signins, checks = _all_stores(path)
    factory.save_app(
        FactoryAppRecord(app_id="app-1", slug="one", title="One", prompt="p")
    )
    task = automations.create_task(_task())
    checks.enqueue(task)
    session, created = workspace.create_or_active(_session())
    signin = signins.create_account("codex", "main")["sign_ins"][0]

    assert created
    assert _tables(path) >= {
        "apps",
        "launches",
        "singletons",
        "automation_tasks",
        "automation_runs",
        "automation_lease",
        "automation_runtime_checks",
        "issue_verification_sessions",
        "provider_accounts",
        "sign_ins",
        "sign_in_leases",
    }
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"

    reopened = FactoryStateStore(db_path=path)
    assert reopened.get_app("app-1").slug == "one"
    assert AutomationStore(path).get_task(task.id).name == "Nightly"
    assert IssueWorkspaceStore(path).get(session.id).number == 9
    assert SignIns(str(path)).sign_in(signin["id"])["name"] == "Sign-in 1"


def test_runtime_check_invalidation_is_atomic_and_stale_checks_write_nothing(tmp_path):
    path = tmp_path / "factory.db"
    store = AutomationStore(path)
    checks = RuntimeCheckQueue(path)
    task = store.create_task(
        _task(
            enabled=True,
            image_digest="sha256:old",
            readiness={"ready": True, "detail": "old", "checks": []},
        )
    )
    edited = store.save_task(
        task.model_copy(update={"name": "Edited"}), expected_revision=task.revision
    )

    with pytest.raises(AutomationConflict, match="revision changed"):
        checks.enqueue(task)

    assert store.get_task(task.id) == edited
    with sqlite3.connect(path) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM automation_runtime_checks"
            ).fetchone()[0]
            == 0
        )

    queue_result = checks.enqueue(edited)
    saved = store.get_task(task.id)
    assert queue_result == {
        "queued": True,
        "readiness": {"ready": False, "detail": QUEUED_DETAIL, "checks": []},
        "image_digest": None,
    }
    assert saved.enabled is False and saved.image_digest is None
    assert saved.updated_at == edited.updated_at  # queueing is not an authoring edit
    assert saved.model_dump()["readiness"] == queue_result["readiness"]
    with sqlite3.connect(path) as connection:
        assert (
            connection.execute(
                "SELECT state FROM automation_runtime_checks WHERE task_id=? AND revision=?",
                (task.id, edited.revision),
            ).fetchone()[0]
            == "queued"
        )


def test_failed_issue_round_write_leaves_the_session_unchanged(tmp_path):
    path = tmp_path / "factory.db"
    store = IssueWorkspaceStore(path)
    session, _ = store.create_or_active(_session())
    store.update_session(
        session.id,
        state="awaiting_answers",
        rounds=[
            VerificationRound(
                index=1,
                state="awaiting",
                questions=[
                    VerificationQuestion(
                        id="q1", text="Proceed?", recommended_answer="Yes"
                    )
                ],
            )
        ],
    )
    before = store.get(session.id)

    with pytest.raises(SessionConflict, match="must be answered"):
        store.submit_answers(session.id, 1, [])
    assert store.get(session.id) == before

    with pytest.raises(SessionNotFound):
        store.update_session("missing-session", state="ready")
    assert store.get(session.id) == before


def test_two_store_instances_contend_for_one_host_lease(tmp_path):
    path = tmp_path / "factory.db"
    automations = AutomationStore(path, clock=lambda: 1000.0)
    workspace = IssueWorkspaceStore(path, automations=automations, clock=lambda: 1000.0)
    task = automations.create_task(
        _task(readiness={"ready": True, "detail": "ok", "checks": []})
    )
    run = automations.create_run(task, "manual")
    session, _ = workspace.create_or_active(_session())
    now = datetime.fromtimestamp(1000.0, tz=timezone.utc)
    barrier = Barrier(2)

    def claim_run():
        barrier.wait()
        return automations.claim_worker_run(run.id, "run-worker", now)

    def claim_session():
        barrier.wait()
        return workspace.claim_queued("session-worker", now)

    with ThreadPoolExecutor(max_workers=2) as pool:
        run_claim, session_claim = list(
            pool.map(lambda fn: fn(), (claim_run, claim_session))
        )

    assert (run_claim is None) != (session_claim is None)
    winner = run.id if run_claim else session.id
    with sqlite3.connect(path) as connection:
        lease = connection.execute(
            "SELECT run_id FROM automation_lease WHERE id=1"
        ).fetchone()
    assert lease[0] == winner


def test_every_store_keeps_the_database_file_private(tmp_path):
    path = tmp_path / "factory.db"
    path.write_bytes(b"")
    path.chmod(0o644)
    _all_stores(path)
    for suffix in ("", "-wal", "-shm"):
        target = Path(str(path) + suffix)
        if target.exists():
            assert _mode(target) == 0o600, target


def test_shared_database_carries_store_payloads_unchanged(tmp_path):
    """Pins the persisted JSON payloads of each store before the connection is centralized."""
    path = tmp_path / "factory.db"
    factory, automations, workspace, signins, checks = _all_stores(path)
    factory.save_repo_catalog(
        RepositoryCatalogCache(
            org="acme",
            repos=[
                CachedGitHubRepo(
                    full_name="acme/widgets",
                    name="widgets",
                    owner="acme",
                    default_branch="main",
                ),
            ],
        )
    )
    task = automations.create_task(
        _task(
            models=[
                {
                    "provider": "codex",
                    "sign_in_id": "main",
                    "model": "gpt",
                    "options": {},
                }
            ]
        )
    )
    checks.enqueue(task)
    session, _ = workspace.create_or_active(_session())
    signin = signins.create_account("codex", "main")["sign_ins"][0]

    with sqlite3.connect(path) as connection:
        task_json = json.loads(
            connection.execute(
                "SELECT data FROM automation_tasks WHERE id=?", (task.id,)
            ).fetchone()[0]
        )
        session_json = json.loads(
            connection.execute(
                "SELECT data FROM issue_verification_sessions WHERE id=?", (session.id,)
            ).fetchone()[0]
        )
        signin_row = connection.execute(
            "SELECT provider,name,state,credentials FROM sign_ins WHERE id=?",
            (signin["id"],),
        ).fetchone()

    assert task_json["id"] == task.id and task_json["revision"] == task.revision
    assert task_json["readiness"]["detail"] == QUEUED_DETAIL
    assert session_json["id"] == session.id and session_json["state"] == "queued"
    assert session_json["model"]["provider"] == "codex"
    assert tuple(signin_row) == ("codex", "Sign-in 1", "unsigned", "{}")


def test_factory_database_owns_wal_timeout_privacy_and_reentrant_transactions(tmp_path):
    from sandbox.factory_db import FactoryDatabase

    path = tmp_path / "factory.db"
    path.write_bytes(b"")
    path.chmod(0o644)
    database = FactoryDatabase(path, busy_timeout_ms=4321)
    migrations = []

    database.register_schema(
        "probe", "CREATE TABLE IF NOT EXISTS probe(id INTEGER)", migrate=migrations.append
    )
    database.register_schema("probe", "CREATE TABLE IF NOT EXISTS probe(id INTEGER)")

    with database.transaction() as connection:
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 4321
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        with database.read() as nested:
            assert nested is connection
            nested.execute("INSERT INTO probe VALUES (1)")

    with database.read() as connection:
        assert connection.execute("SELECT COUNT(*) FROM probe").fetchone()[0] == 1
        with pytest.raises(RuntimeError, match="read-only"):
            with database.transaction():
                pass

    assert len(migrations) == 1
    for suffix in ("", "-wal", "-shm"):
        target = Path(str(path) + suffix)
        if target.exists():
            assert _mode(target) == 0o600
