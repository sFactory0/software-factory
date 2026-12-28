"""The in-process timer only wakes the Quota Refresher; the durable claim decides what is due."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import threading
import time
from unittest.mock import MagicMock

import pytest

from quota_support import NOW
from sandbox.quotas import _scheduler, execute_refresh
from sandbox.quotas._models import QuotaState
from sandbox.quotas._policy import NoPingPeriod, PingSettings, QuotaPolicy
from sandbox.quotas._scheduler import run_scheduled_tick, seconds_until_next_tick, start_quota_scheduler

pytestmark = pytest.mark.slow_sandbox


def seed_last_scheduled(store, minutes_ago):
    """Pretend the last claimed Scheduled Refresher Run happened `minutes_ago` minutes before NOW."""
    state = QuotaState(last_scheduled_at=NOW - timedelta(minutes=minutes_ago))
    with store._tx() as conn:
        store._db_put_singleton(conn, "quotas", state, updated_at=NOW.isoformat())


@pytest.mark.parametrize("now", [0.0, 0.4, 1.0, 120.5, 299.0, 299.999, 1_796_083_201.3, 1_796_083_499.9])
def test_ticks_land_on_wall_clock_multiples_of_five_minutes(now):
    wake = now + seconds_until_next_tick(now)
    assert wake % 300 == pytest.approx(0, abs=1) or wake % 300 == pytest.approx(300, abs=1)
    assert 1 <= seconds_until_next_tick(now) <= 300


def test_a_wake_exactly_on_a_boundary_waits_for_the_next_one():
    assert seconds_until_next_tick(600.0) == 300
    assert seconds_until_next_tick(599.5) == 1  # Never a zero-length sleep.


def test_a_tick_that_is_not_due_claims_nothing_and_creates_no_run(store):
    seed_last_scheduled(store, minutes_ago=10)
    dispatch = MagicMock()
    assert run_scheduled_tick(store, dispatch) is None
    dispatch.assert_not_called()
    state = store.get_quota_state()
    assert (state.active_run, state.history, state.last_run) == (None, [], None)
    assert state.last_scheduled_at == NOW - timedelta(minutes=10)


def test_the_first_tick_ever_is_due_and_starts_exactly_one_run(store):
    dispatch = MagicMock()
    run = run_scheduled_tick(store, dispatch)
    dispatch.assert_called_once_with(run)
    assert run.source == "cron"
    state = store.get_quota_state()
    assert state.active_run.id == run.id
    assert state.last_scheduled_at == NOW


def test_a_tick_after_the_ping_interval_is_due(store):
    seed_last_scheduled(store, minutes_ago=30)
    dispatch = MagicMock()
    assert run_scheduled_tick(store, dispatch) is not None
    assert dispatch.call_count == 1


def test_a_tick_while_a_run_is_in_progress_starts_nothing(store):
    store.claim_quota_run("manual")
    dispatch = MagicMock()
    assert run_scheduled_tick(store, dispatch) is None
    dispatch.assert_not_called()


def test_two_simultaneous_ticks_start_one_run(store):
    dispatch = MagicMock()
    barrier = threading.Barrier(2)

    def tick():
        barrier.wait()
        return run_scheduled_tick(store, dispatch)

    with ThreadPoolExecutor(2) as pool:
        results = [future.result() for future in [pool.submit(tick), pool.submit(tick)]]
    assert sum(result is not None for result in results) == 1
    assert dispatch.call_count == 1


def test_a_run_that_cannot_be_dispatched_releases_its_claim_and_reports_the_failure(store):
    dispatch = MagicMock(side_effect=RuntimeError("admission closed"))
    with pytest.raises(RuntimeError):
        run_scheduled_tick(store, dispatch)
    state = store.get_quota_state()
    assert state.active_run is None
    assert (state.last_run.status, state.last_run.error) == ("error", "Quota refresher worker could not be dispatched")


def test_the_thread_ticks_on_schedule_survives_a_failing_tick_and_stops_on_shutdown(store, monkeypatch, caplog):
    monkeypatch.setattr(_scheduler, "seconds_until_next_tick", lambda now: 0.01)
    ticked = threading.Event()
    calls = []

    def flaky(_store, _dispatch):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("storage unavailable")
        ticked.set()

    monkeypatch.setattr(_scheduler, "run_scheduled_tick", flaky)
    stop = start_quota_scheduler(store, MagicMock())
    thread = next(t for t in threading.enumerate() if t.name == "quota-refresher-timer")
    assert thread.daemon
    assert ticked.wait(timeout=5)
    stop()
    assert not thread.is_alive()
    # The failure is logged by exception type only; its message may carry provider or storage detail.
    assert "RuntimeError" in caplog.text
    assert "storage unavailable" not in caplog.text
    settled = len(calls)
    time.sleep(0.1)
    assert len(calls) == settled  # No tick after shutdown.


def test_shutdown_does_not_wait_out_the_five_minute_sleep(store):
    stop = start_quota_scheduler(store, MagicMock())
    thread = next(t for t in threading.enumerate() if t.name == "quota-refresher-timer")
    started = time.monotonic()
    stop()
    assert not thread.is_alive()
    assert time.monotonic() - started < 5


def tick_and_execute(store):
    """A scheduled tick whose dispatcher runs the refresher inline, as the background thread would."""
    return run_scheduled_tick(store, lambda run: execute_refresh(store, run))


def actions(store):
    return {row.provider: row.action for row in store.get_quota_state().profiles}


def test_a_scheduled_run_pings_every_provider_whose_ping_setting_is_on(store, accounts):
    assert tick_and_execute(store) is not None
    assert actions(store) == {"antigravity": "pinged", "codex": "pinged"}


def test_a_scheduled_run_honors_the_ping_settings(store, accounts):
    store.set_quota_policy(QuotaPolicy(ping=PingSettings(codex=False)))
    tick_and_execute(store)
    assert actions(store) == {"antigravity": "pinged", "codex": "ping_disabled"}
    assert accounts.ping.call_count == 1


def test_a_scheduled_run_honors_the_no_ping_period(store, accounts):
    store.set_quota_policy(QuotaPolicy(no_ping=NoPingPeriod(start="20:00", end="21:00", timezone="Asia/Kolkata")))
    tick_and_execute(store)  # 15:00 UTC is 20:30 in Asia/Kolkata.
    assert actions(store) == {"antigravity": "no_ping_period", "codex": "no_ping_period"}
    accounts.ping.assert_not_called()
    assert accounts.fetch_numbers.call_count == 2  # Quotas are still observed.


def test_a_scheduled_run_honors_the_ping_interval(store, accounts):
    seed_last_scheduled(store, minutes_ago=30)
    store.set_quota_policy(QuotaPolicy(interval_minutes=60))
    assert tick_and_execute(store) is None
    assert store.get_quota_state().history == []
    accounts.fetch_numbers.assert_not_called()
