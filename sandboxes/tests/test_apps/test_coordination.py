"""Verify named state transitions across independent OS processes sharing one SQLite file."""

from concurrent.futures import ProcessPoolExecutor
import multiprocessing
import sqlite3
from unittest.mock import MagicMock

import pytest

from sandbox.apps import CreateAppPayload, FactoryAppRecord, FactoryStateStore, LaunchCoordinator, LaunchRequestRecord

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
    app, launch = LaunchCoordinator(store=store, env={}).create_and_dispatch(CreateAppPayload(
        prompt="Same app", provider="antigravity", model="gemini-helium",
    ))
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
        _, launch = coordinator.create_and_dispatch(CreateAppPayload(
            prompt=prompt, provider="antigravity", model="gemini-helium",
        ))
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
    from sandbox.writing_model import FactorySettings

    store = FactoryStateStore(root_dir=tmp_path)
    store.get_agent_config()
    store._before_commit = lambda: (_ for _ in ()).throw(RuntimeError("sqlite commit failed"))
    with pytest.raises(RuntimeError, match="sqlite commit failed"):
        store.save_factory_settings("codex-luna", None)
    with store._tx(read_only=True) as conn:
        assert store._db_get_singleton(conn, "factory_settings", FactorySettings) is None
    assert store.get_agent_config()[0]["writing_model"]["selected"] == "antigravity-helium"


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
    _, request = coordinator.create_and_dispatch(CreateAppPayload(
        prompt="Test remote state", provider="antigravity", model="gemini-helium",
    ))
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
