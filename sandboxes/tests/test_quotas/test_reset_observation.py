"""Observe a delayed provider reset without ever repeating the successful ping."""

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.quotas import _runner, _state
from sandbox.quotas._models import QuotaError, QuotaNumbers, Window

pytestmark = pytest.mark.slow_sandbox

NOW = datetime(2026, 11, 30, 1, 43, 58, tzinfo=timezone.utc)


def numbers(reset=None):
    return QuotaNumbers(five_hour=Window(remaining_pct=100, reset_at=reset), weekly=Window(remaining_pct=94))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    monkeypatch.setattr(_state, "utc_now", lambda: NOW)
    monkeypatch.setattr(_runner, "utc_now", lambda: NOW)
    monkeypatch.setattr(_runner, "sleep", MagicMock(), raising=False)
    account = MagicMock()
    account.fetch_numbers.return_value = numbers()
    return store, account


def check(store, account, source="manual"):
    run = store.claim_quota_run(source)
    row = _runner._check_profile(store, run, "claude", "card-claude", lambda: nullcontext(account))
    run.profiles.append(row)
    return store.finish_quota_run(run).profiles[0]


def test_delayed_reset_is_confirmed_without_another_ping(setup):
    store, account = setup
    reset = NOW + timedelta(hours=5)
    account.fetch_numbers.side_effect = [numbers(), numbers(), numbers(), numbers(reset)]
    row = check(store, account)
    assert row.quota.five_hour.reset_at == reset
    assert row.reset_pending is False
    account.ping.assert_called_once()
    assert account.fetch_numbers.call_count == 4


def test_unconfirmed_reset_stays_pending_through_checks_and_cooldown(setup):
    store, account = setup
    row = check(store, account)
    assert row.reset_pending is True
    assert row.quota.five_hour.reset_at is None
    assert row.error is None
    assert row.last_ping_attempt_at == NOW
    assert 2 < account.fetch_numbers.call_count <= 7
    assert check(store, account, "check").reset_pending is True
    assert check(store, account).reset_pending is True
    account.ping.assert_called_once()
    account.fetch_numbers.return_value = numbers(NOW + timedelta(hours=5))
    assert check(store, account, "check").reset_pending is False
    account.ping.assert_called_once()


def test_pending_observation_is_visible_while_waiting(setup, monkeypatch):
    store, account = setup
    observations = []
    monkeypatch.setattr(_runner, "sleep", lambda _: observations.append(store.get_quota_state().profiles[0]))
    check(store, account)
    assert observations
    assert all(row.reset_pending and row.last_ping_at == NOW for row in observations)
    assert all(row.quota.five_hour.reset_at is None for row in observations)


def test_existing_reset_does_not_wait_or_retry(setup):
    store, account = setup
    account.fetch_numbers.side_effect = [numbers(), numbers(NOW + timedelta(hours=5))]
    row = check(store, account)
    assert row.reset_pending is False
    _runner.sleep.assert_not_called()
    assert account.fetch_numbers.call_count == 2


def test_rechecks_stop_near_the_shared_run_budget(setup, monkeypatch):
    store, account = setup
    monkeypatch.setattr(_runner, "utc_now", lambda: NOW + timedelta(minutes=8))
    row = check(store, account)
    assert row.reset_pending is True
    assert account.fetch_numbers.call_count == 2
    _runner.sleep.assert_not_called()
    account.ping.assert_called_once()


def test_quota_failure_after_successful_ping_preserves_pending_and_cooldown(setup):
    store, account = setup
    account.fetch_numbers.side_effect = [numbers(), QuotaError("Claude quota service is rate limited")]
    row = check(store, account)
    assert row.error == "Claude quota service is rate limited"
    assert row.reset_pending is True
    assert row.last_ping_at == NOW
    assert row.quota is None
    account.fetch_numbers.side_effect = None
    account.fetch_numbers.return_value = numbers()
    check(store, account)
    account.ping.assert_called_once()


def test_stale_observer_cannot_publish_into_a_new_run(setup, monkeypatch):
    store, account = setup
    check(store, account)
    old = store.claim_quota_run("check")
    row = store.get_quota_state().profiles[0]
    monkeypatch.setattr(_state, "utc_now", lambda: NOW + timedelta(minutes=13))
    fresh = store.claim_quota_run("check")
    with pytest.raises(ValueError, match="execution claim"):
        store.record_quota_observation(old.id, row)
    assert store.get_quota_state().active_run.id == fresh.id
