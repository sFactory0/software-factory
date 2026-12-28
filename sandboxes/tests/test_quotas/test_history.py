"""Retain all recent runs on disk while serving only one page to dashboard callers."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.quotas import _state
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox

NOW = datetime(2026, 11, 30, 7, tzinfo=timezone.utc)


@pytest.fixture
def history(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    for hours in [74, 73, 72, *reversed(range(45))]:
        moment = NOW - timedelta(hours=hours)
        monkeypatch.setattr(_state, "utc_now", lambda: moment)
        run = store.claim_quota_run("cron")
        run.status = "ok"
        run.finished_at = moment
        store.finish_quota_run(run)
    monkeypatch.setattr(_state, "utc_now", lambda: NOW)
    return store


def test_retains_every_run_within_72_hours_including_boundary(history):
    state = history.get_quota_state()
    assert len(state.history) == 46
    assert all(run.status == "ok" for run in state.history)
    assert state.history[-1].started_at == NOW - timedelta(hours=72)
    with history._tx(read_only=True) as conn:
        from sandbox.quotas._models import QuotaState
        stored = history._db_get_singleton(conn, "quotas", QuotaState)
    assert len(stored.history) == 46


def test_expired_history_is_hidden_on_read_and_deleted_by_next_cron(history, monkeypatch):
    monkeypatch.setattr(_state, "utc_now", lambda: NOW + timedelta(days=4))
    # GET remains pure/read-only, including while maintenance is closed.
    history._before_commit = MagicMock(side_effect=AssertionError("Read must not commit writes"))
    assert history.get_quota_state().history == []
    history._before_commit.assert_not_called()
    history._before_commit = MagicMock()
    history.finish_quota_run(history.claim_quota_run("cron"))
    assert len(history.get_quota_state().history) == 1
    with history._tx(read_only=True) as conn:
        import json
        stored = json.loads(conn.execute("SELECT data_json FROM singletons WHERE name='quotas'").fetchone()[0])
    assert len(stored["history"]) == 1


def test_api_pages_20_runs_and_never_returns_full_history(history, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "admin")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    set_default_store(history)
    try:
        with TestClient(create_app()) as client:
            assert client.get("/api/quotas?page=2").status_code == 401
            client.auth = ("admin", "password")
            first = client.get("/api/quotas").json()
            second = client.get("/api/quotas?page=2").json()
            final = client.get("/api/quotas?page=3").json()
            assert len(first["history"]) == len(second["history"]) == 20
            assert len(final["history"]) == 6
            assert first["history_total"] == second["history_total"] == 46
            assert second["history_page"] == 2
            assert second["history_page_size"] == 20
            assert {r["id"] for r in first["history"]}.isdisjoint(r["id"] for r in second["history"])
            assert client.get("/api/quotas?page=999").json()["history_page"] == 3
            assert client.get("/api/quotas?page=0").status_code == 422
            saved = client.put("/api/quotas/policy", json={**first["policy"], "interval_minutes": 60}).json()
            assert len(saved["history"]) == 20
            assert saved["policy"]["interval_minutes"] == 60
    finally:
        set_default_store(None)
