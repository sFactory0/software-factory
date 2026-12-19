"""Verify named state transitions across independent OS processes sharing one SQLite file."""

from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
import multiprocessing
import sqlite3
from unittest.mock import MagicMock
import uuid

import pytest

from sandbox.apps import CreateAppPayload, FactoryAppRecord, FactoryStateStore, LaunchCoordinator, LaunchRequestRecord
from sandbox.automation_runtime._checks import RuntimeCheckQueue
from sandbox.automations import AutomationStore, ModelSelection, Task
from sandbox.issue_workspace import IssueVersion, IssueWorkspaceStore, VerificationSession
from sandbox.sign_ins import SignIns

pytestmark = pytest.mark.slow_sandbox


_SPAWN = multiprocessing.get_context("spawn")


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "factory.db"
    FactoryStateStore(db_path=path)  # create the schema before worker processes race to open it
    return str(path)


@pytest.fixture(scope="module")
def workers():
    """Real spawned OS processes: each opens its own FactoryStateStore on the shared db_path.

    Module scope pays the spawn-and-import cost once per module. Every task gets its own db_path
    and no task depends on what an earlier task left in its process.
    """
    with ProcessPoolExecutor(max_workers=4, mp_context=_SPAWN) as pool:
        yield pool


def _create_and_claim(db_path, index):
    store = FactoryStateStore(db_path=db_path)
    app, launch = LaunchCoordinator(store=store, env={}).create_and_dispatch(CreateAppPayload(prompt="Same app"))
    return app, launch, store.claim_launch_execution(launch.request_id)


def _reserve(db_path, request_id):
    return FactoryStateStore(db_path=db_path).reserve_dev_port("sb-shared", request_id=request_id)


def _reserve_one_port(db_path):
    app, launch, _ = _create_and_claim(db_path, 0)
    return app, launch, FactoryStateStore(db_path=db_path).reserve_dev_port("sb-shared", request_id=launch.request_id)


def _inspect_after_restart(db_path, request_id):
    store = FactoryStateStore(db_path=db_path)
    return store.claim_launch_execution(request_id), store.reserve_dev_port("sb-shared", request_id=request_id)


def test_independent_workers_get_unique_slugs_and_ports_on_one_sandbox(db_path, workers):
    records = list(workers.map(_create_and_claim, [db_path] * 8, range(8)))
    assert len({app.slug for app, _, _ in records}) == 8
    assert all(executed for _, _, executed in records)
    store = FactoryStateStore(db_path=db_path)
    request_ids = [launch.request_id for _, launch, _ in records]
    ports = list(workers.map(_reserve, [db_path] * 8, request_ids))
    assert sorted(ports) == list(range(3001, 3009))
    # Reservations and execution delivery are idempotent across fresh stores in fresh processes.
    assert list(workers.map(_reserve, [db_path] * 8, request_ids)) == ports
    assert not store.claim_launch_execution(request_ids[0])
    assert {a.dev_port for a in store.list_apps()} == set(ports)


def test_ports_already_listening_inside_the_sandbox_are_skipped(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    coordinator = LaunchCoordinator(store=store, env={})
    ports = []
    for prompt in ("One", "Two"):
        _, launch = coordinator.create_and_dispatch(CreateAppPayload(prompt=prompt))
        ports.append(store.reserve_dev_port("sb-shared", request_id=launch.request_id, skip=frozenset({3001, 3003})))
    assert ports == [3002, 3004]


def test_a_sandbox_published_by_its_launch_survives_the_owner_failing_before_siblings_attach(db_path, workers):
    app, launch, _ = workers.submit(_create_and_claim, db_path, 0).result()
    store = FactoryStateStore(db_path=db_path)
    store.update_launch(launch.request_id, created_sandbox_id="sb-shared", published_sandbox_id="sb-shared")
    store.delete_app(app.app_id)
    result, terminate = store.fail_launch_request(
        app, launch, current_step="starting_thread", sandbox_id="sb-shared", t3_url="https://t3.test", error="deleted",
    )
    assert not terminate
    assert result.app is None


def test_a_failed_launch_terminates_only_the_container_it_created(db_path, workers):
    app, launch, _ = workers.submit(_create_and_claim, db_path, 0).result()
    store = FactoryStateStore(db_path=db_path)
    store.update_launch(launch.request_id, created_sandbox_id="sb-private")
    _, terminate = store.fail_launch_request(
        app, launch, current_step="launching_sandbox", sandbox_id="sb-private", t3_url="https://t3.test", error="failed",
    )
    assert terminate
    _, terminate_other = store.fail_launch_request(
        app, launch, current_step="launching_sandbox", sandbox_id="sb-someone-elses", t3_url="https://t3.test", error="failed",
    )
    assert not terminate_other


def test_a_sibling_attached_to_the_sandbox_protects_it_from_the_owners_failure(db_path, workers):
    owner, owner_launch, _ = workers.submit(_create_and_claim, db_path, 0).result()
    sibling, _, _ = workers.submit(_create_and_claim, db_path, 1).result()
    store = FactoryStateStore(db_path=db_path)
    store.update_launch(owner_launch.request_id, created_sandbox_id="sb-shared")
    store.update_app(sibling.app_id, sandbox_id="sb-shared")
    _, terminate = store.fail_launch_request(
        owner, owner_launch, current_step="launching_sandbox", sandbox_id="sb-shared", t3_url="https://t3.test", error="late",
    )
    assert not terminate


def test_commit_failure_rolls_back_the_whole_transition(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    store._before_commit = lambda: (_ for _ in ()).throw(RuntimeError("sqlite commit failed"))
    with pytest.raises(RuntimeError, match="sqlite commit failed"):
        store.create_issue_draft({"repo": "org/app", "raw_text": "hello"})
    assert store.list_issue_drafts() == []


def test_full_launch_and_duplicate_delivery_is_inert(tmp_path):
    from .multi_app_sandbox import MultiAppFakeSandbox
    from sandbox.core import LaunchResponse

    sb = MultiAppFakeSandbox()
    launch_fn = MagicMock(return_value=(sb, LaunchResponse(
        sandbox_id=sb.object_id, app_name="builder-sandbox", sandbox_name="builder-sandbox", t3_url="https://t3.test",
    )))
    coordinator = LaunchCoordinator(
        store=FactoryStateStore(root_dir=tmp_path), env={}, launch_fn=launch_fn,
        sandbox_from_id_fn=lambda *args, **kwargs: sb,
    )
    _, request = coordinator.create_and_dispatch(CreateAppPayload(prompt="Test remote state"))
    response = coordinator.execute_launch_request(request.request_id)
    assert response.request.status == "ready"
    assert response.app.dev_port == 3001
    repeated = coordinator.execute_launch_request(request.request_id)
    assert repeated.request.status == "ready"
    assert launch_fn.call_count == 1


def test_a_corrupt_feature_record_is_skipped_rather_than_breaking_the_listing(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "INSERT INTO sandbox_features (sandbox_id, profile, status, created_at, updated_at, data_json) "
            "VALUES ('sb-bad', NULL, 'ready', '2999-01-01T00:00:00+00:00', '2999-01-01T00:00:00+00:00', '{corrupt')"
        )
    assert store.list_sandbox_features() == []
    assert store.get_sandbox_features("sb-bad") is None


def test_new_process_retains_the_port_reservations_of_an_exited_one(db_path):
    with ProcessPoolExecutor(max_workers=1, mp_context=_SPAWN) as first:
        app, launch, port = first.submit(_reserve_one_port, db_path).result()
    assert port == 3001
    with ProcessPoolExecutor(max_workers=1, mp_context=_SPAWN) as second:
        outcome = second.submit(_inspect_after_restart, db_path, launch.request_id).result()
    assert outcome == (False, 3001)


def test_superseded_launch_cannot_publish_progress_or_completion(db_path, workers):
    app, launch, _ = workers.submit(_create_and_claim, db_path, 0).result()
    store = FactoryStateStore(db_path=db_path)
    store.create_app_and_launch(app.model_copy(update={"latest_request_id": "req-replacement"}),
                                LaunchRequestRecord(request_id="req-replacement", app_id=app.app_id))
    with pytest.raises(RuntimeError, match="superseded"):
        store.record_launch_stage(launch.request_id, "starting_thread", "Late progress")
    with pytest.raises(RuntimeError, match="superseded"):
        store.complete_launch_request(app.app_id, launch.request_id, {})
    assert store.get_app(app.app_id).latest_request_id == "req-replacement"
    assert store.get_launch("req-replacement").status == "queued"


def _cross_store_session():
    return VerificationSession(
        id=uuid.uuid4().hex,
        repo="acme/widgets",
        number=9,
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


@pytest.fixture
def shared_db_path(tmp_path):
    path = tmp_path / "factory.db"
    FactoryStateStore(db_path=path)
    AutomationStore(path)
    IssueWorkspaceStore(path)
    SignIns(str(path))  # the Sign-in tables, created before any worker process opens the file
    return str(path)


def _write_cross_store_records(db_path):
    automations = AutomationStore(db_path)
    task = automations.create_task(
        Task(id="cross-task", name="Cross", repo="acme/widgets")
    )
    RuntimeCheckQueue(db_path).enqueue(task)
    workspace = IssueWorkspaceStore(db_path, automations=automations)
    session, _ = workspace.create_or_active(_cross_store_session())
    return task.id, session.id


def _claim_run_against_session(db_path, barrier):
    automations = AutomationStore(db_path)
    task = automations.create_task(
        Task(id="lease-task", name="Lease", repo="acme/widgets")
    )
    run = automations.create_run(task, "manual")
    barrier.wait(timeout=30)
    claimed = automations.claim_worker_run(
        run.id, "run-worker", datetime.now(timezone.utc)
    )
    return ("run", run.id, claimed[1]) if claimed else None


def _claim_session_against_run(db_path, barrier):
    workspace = IssueWorkspaceStore(db_path)
    barrier.wait(timeout=30)
    claimed = workspace.claim_queued("session-worker", datetime.now(timezone.utc))
    return ("session", claimed[0].id, claimed[1]) if claimed else None


def test_cross_store_lease_claim_has_one_owner_across_processes(
    shared_db_path, workers
):
    session, _ = IssueWorkspaceStore(shared_db_path).create_or_active(
        _cross_store_session()
    )
    with _SPAWN.Manager() as manager:
        barrier = manager.Barrier(2)
        run_future = workers.submit(_claim_run_against_session, shared_db_path, barrier)
        session_future = workers.submit(
            _claim_session_against_run, shared_db_path, barrier
        )
        claims = [
            claim for claim in (run_future.result(), session_future.result()) if claim
        ]

    assert len(claims) == 1
    kind, claimed_id, fence = claims[0]
    assert fence == 1
    assert (kind == "session") == (claimed_id == session.id)
    with sqlite3.connect(shared_db_path) as connection:
        assert (
            connection.execute(
                "SELECT run_id FROM automation_lease WHERE id=1"
            ).fetchone()[0]
            == claimed_id
        )


def test_a_new_process_reads_tasks_checks_and_sessions_written_by_other_stores(
    shared_db_path, workers
):
    FactoryStateStore(db_path=shared_db_path).save_app(
        FactoryAppRecord(app_id="cross-app", slug="cross", title="Cross", prompt="p")
    )
    task_id, session_id = workers.submit(
        _write_cross_store_records, shared_db_path
    ).result()

    factory = FactoryStateStore(db_path=shared_db_path)
    assert factory.get_app("cross-app").slug == "cross"
    assert AutomationStore(shared_db_path).get_task(task_id).readiness.ready is False
    assert IssueWorkspaceStore(shared_db_path).get(session_id).state == "queued"
    assert RuntimeCheckQueue(shared_db_path).claim() == (task_id, 1)
    with sqlite3.connect(shared_db_path) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
