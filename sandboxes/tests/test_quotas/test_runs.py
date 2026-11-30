"""Exercise state-authority dispatch, policy, errors, and overlapping requests together."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from sandbox.apps._state_rpc import FactoryStateClient, dispatch_state_operation
from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.quotas import _runner, _routes, _state
from sandbox.quotas._models import QuotaError, QuotaNumbers, Window
from sandbox.web import create_app

NOW = datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def store(tmp_path, monkeypatch):
    authority = FactoryStateStore(tmp_path)
    monkeypatch.setattr(_state, "utc_now", lambda: NOW)
    monkeypatch.setattr(_runner, "utc_now", lambda: NOW)
    return FactoryStateClient(lambda op, args, kwargs: dispatch_state_operation(authority, op, args, kwargs))


@pytest.fixture
def accounts(monkeypatch):
    account = MagicMock()
    account.fetch_numbers.return_value = QuotaNumbers(five_hour=Window(remaining_pct=100), weekly=Window(remaining_pct=50))
    monkeypatch.setattr(_runner._antigravity, "configured_profiles", lambda: [("custom", "secret")])
    monkeypatch.setattr(_runner._antigravity, "AntigravityProfile", lambda _: account)

    @contextmanager
    def codex(store):
        yield account

    monkeypatch.setattr(_runner._codex, "open_profile", codex)
    return account


def test_check_only_does_not_send_prompts(store, accounts):
    run = store.claim_quota_run("check")
    result = _runner.execute_refresh(store, run)
    accounts.ping.assert_not_called()
    assert result.last_run.status == "ok"
    assert {row.profile for row in result.profiles} == {"custom", "B"}
    assert all(row.action == "check_only" for row in result.profiles)


def test_serialized_claim_and_durable_ping_cooldown(store, accounts):
    run = store.claim_quota_run("manual")
    assert store.claim_quota_run("cron") is None
    result = _runner.execute_refresh(store, run)
    assert accounts.ping.call_count == 2
    assert all(row.last_ping_attempt_at == NOW for row in result.profiles)
    _runner.execute_refresh(store, store.claim_quota_run("manual"))
    assert accounts.ping.call_count == 2  # Full quota rounded to 100 must not trigger duplicate prompts.


@pytest.mark.parametrize("hour,minute,expected", [(18, 29, "ok"), (18, 30, "skipped_quiet_hours"), (0, 29, "skipped_quiet_hours"), (0, 30, "ok")])
def test_ist_quiet_hours(store, accounts, monkeypatch, hour, minute, expected):
    # UTC 18:30 is 00:00 IST, UTC 00:30 is 06:00 IST.
    now = NOW.replace(hour=hour, minute=minute)
    monkeypatch.setattr(_runner, "utc_now", lambda: now)
    result = _runner.execute_refresh(store, store.claim_quota_run("cron"))
    assert result.last_run.status == expected


def test_pause_blocks_cron_but_manual_is_explicit_override(store, accounts):
    store.set_quota_enabled(False)
    assert _runner.execute_refresh(store, store.claim_quota_run("cron")).last_run.status == "skipped_paused"
    accounts.ping.assert_not_called()
    assert _runner.execute_refresh(store, store.claim_quota_run("manual")).last_run.status == "ok"
    assert accounts.ping.call_count == 2


def test_failed_numbers_are_logged_and_never_pinged(store, accounts):
    accounts.fetch_numbers.side_effect = QuotaError("Weekly quota unavailable")
    result = _runner.execute_refresh(store, store.claim_quota_run("manual"))
    accounts.ping.assert_not_called()
    assert result.last_run.status == "error"
    assert result.profiles[0].quota is None
    assert result.history[0].profiles[0].error == "Weekly quota unavailable"


def test_failed_ping_is_not_retried_in_same_window(store, accounts):
    accounts.ping.side_effect = QuotaError("Dummy request timed out")
    _runner.execute_refresh(store, store.claim_quota_run("manual"))
    _runner.execute_refresh(store, store.claim_quota_run("manual"))
    assert accounts.ping.call_count == 2


def test_lease_recovery_preserves_recent_history_and_fencing(store):
    old = store.claim_quota_run("manual")
    monkeypatch_time = NOW + timedelta(minutes=13)
    from unittest.mock import patch
    with patch.object(_state, "utc_now", return_value=monkeypatch_time):
        fresh = store.claim_quota_run("manual")
        assert fresh.id != old.id
        with pytest.raises(ValueError):
            store.reserve_quota_ping(old.id, "codex", "B")
        with pytest.raises(ValueError):
            store.finish_quota_run(old)
        store.finish_quota_run(fresh)
        for _ in range(25):
            store.finish_quota_run(store.claim_quota_run("check"))
    assert len(store.get_quota_state().history) == 27


def test_api_auth_settings_dispatch_and_overlap(store, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "admin")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    dispatch = MagicMock()
    monkeypatch.setattr(_routes, "_dispatch", dispatch)
    set_default_store(store)
    try:
        with TestClient(create_app()) as client:
            assert client.get("/api/quotas").status_code == 401
            client.auth = ("admin", "password")
            assert client.post("/api/quotas/settings", json={"enabled": False}).json()["enabled"] is False
            assert client.post("/api/quotas/refresh", json={"source": "check"}).status_code == 202
            assert client.post("/api/quotas/refresh", json={"source": "manual"}).status_code == 409
            assert client.get("/api/quotas").json()["active_run"]["source"] == "check"
            dispatch.assert_called_once()
    finally:
        set_default_store(None)
