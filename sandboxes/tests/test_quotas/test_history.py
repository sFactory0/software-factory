"""Retain recent runs for 48 hours on disk while serving only one page to dashboard callers."""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.quotas import _state
from sandbox.quotas._policy import QuotaPolicy
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox

NOW = datetime(2026, 11, 30, 7, tzinfo=timezone.utc)


@pytest.fixture
def history(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    for hours in [50, 49, 48, *reversed(range(45))]:
        moment = NOW - timedelta(hours=hours)
        monkeypatch.setattr(_state, "utc_now", lambda: moment)
        run = store.claim_quota_run("cron")
        run.status = "ok"
        run.finished_at = moment
        store.finish_quota_run(run)
    monkeypatch.setattr(_state, "utc_now", lambda: NOW)
    return store


def stored_history(store):
    with store._tx(read_only=True) as conn:
        row = conn.execute("SELECT data_json FROM singletons WHERE name='quotas'").fetchone()[0]
    return json.loads(row)["history"]


def test_retains_every_run_within_48_hours_including_boundary_without_committing_on_read(history):
    history._before_commit = MagicMock(side_effect=AssertionError("Read must not commit writes"))
    state = history.get_quota_state()
    history._before_commit.assert_not_called()
    assert len(state.history) == 46
    assert all(run.status == "ok" for run in state.history)
    assert state.history[-1].started_at == NOW - timedelta(hours=48)
    assert len(stored_history(history)) == 46


def test_expired_history_is_hidden_on_read_and_deleted_by_mutating_writes(history, monkeypatch):
    monkeypatch.setattr(_state, "utc_now", lambda: NOW + timedelta(days=4))
    # GET remains pure/read-only, including while maintenance is closed.
    history._before_commit = MagicMock(side_effect=AssertionError("Read must not commit writes"))
    assert history.get_quota_state().history == []
    history._before_commit.assert_not_called()
    history._before_commit = MagicMock()
    history.set_quota_policy(QuotaPolicy())
    assert stored_history(history) == []
    history.finish_quota_run(history.claim_quota_run("cron"))
    assert len(history.get_quota_state().history) == 1
    assert len(stored_history(history)) == 1


def test_api_pages_3_runs_and_never_returns_full_history(history, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "admin")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    set_default_store(history)
    try:
        with TestClient(create_app()) as client:
            assert client.get("/api/quotas?page=2").status_code == 401
            client.auth = ("admin", "password")
            first = client.get("/api/quotas").json()
            second = client.get("/api/quotas?page=2").json()
            final = client.get("/api/quotas?page=16").json()
            assert len(first["history"]) == len(second["history"]) == 3
            assert len(final["history"]) == 1
            assert first["history_total"] == second["history_total"] == 46
            assert first["history_page"] == 1
            assert second["history_page"] == 2
            assert first["history_page_size"] == second["history_page_size"] == 3
            assert {r["id"] for r in first["history"]}.isdisjoint(r["id"] for r in second["history"])
            clamped = client.get("/api/quotas?page=999").json()
            assert clamped["history_page"] == 16
            assert len(clamped["history"]) == 1
            assert client.get("/api/quotas?page=0").status_code == 422
            saved = client.put("/api/quotas/policy", json={**first["policy"], "interval_minutes": 60}).json()
            assert len(saved["history"]) == 3
            assert saved["history_page_size"] == 3
            assert saved["policy"]["interval_minutes"] == 60
    finally:
        set_default_store(None)
