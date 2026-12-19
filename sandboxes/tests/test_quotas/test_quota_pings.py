"""Pings obey the policy: per-provider settings, the no-ping period, and what manual runs may bypass."""

from datetime import datetime, timezone

import pytest

from quota_support import NOW, set_clock
from sandbox.quotas import _runner
from sandbox.quotas._models import QuotaNumbers, Window
from sandbox.quotas._policy import NoPingPeriod, PingSettings, QuotaPolicy

pytestmark = pytest.mark.slow_sandbox


UTC = timezone.utc
IST_0230 = datetime(2026, 11, 27, 21, 0, tzinfo=UTC)  # 02:30 in Asia/Kolkata, inside the default period
CARD = "card-codex"  # A stand-in Provider Account id: reservations are keyed by the card, whatever its id.


def policy(*, off=(), period=None, **fields):
    ping = PingSettings(**{name: False for name in off})
    return QuotaPolicy(ping=ping, no_ping=period or NoPingPeriod(), **fields)


def refresh(store, source, **settings):
    if settings:
        store.set_quota_policy(policy(**settings))
    return _runner.execute_refresh(store, store.claim_quota_run(source))


def actions(state):
    return {row.provider: row.action for row in state.profiles}


def test_scheduled_runs_ping_outside_the_no_ping_period(store, accounts):
    state = refresh(store, "cron")
    assert actions(state) == {"antigravity": "pinged", "codex": "pinged"}
    assert accounts.ping.call_count == 2


def test_the_no_ping_period_still_observes_quotas_and_never_skips_the_whole_run(store, accounts, monkeypatch):
    set_clock(monkeypatch, IST_0230)
    state = refresh(store, "cron")
    accounts.ping.assert_not_called()
    assert accounts.fetch_numbers.call_count == 2
    assert state.last_run.status == "ok"
    assert actions(state) == {"antigravity": "no_ping_period", "codex": "no_ping_period"}
    assert all(row.quota is not None and row.checked_at == IST_0230 for row in state.profiles)
    assert all(row.last_ping_attempt_at is None for row in state.profiles)  # No reservation was spent.


@pytest.mark.parametrize("hour,minute,action", [(18, 29, "pinged"), (18, 30, "no_ping_period"), (0, 29, "no_ping_period"), (0, 30, "pinged")])
def test_the_default_period_runs_from_00_00_to_06_00_ist(store, accounts, monkeypatch, hour, minute, action):
    # UTC 18:30 is 00:00 IST, UTC 00:30 is 06:00 IST.
    set_clock(monkeypatch, NOW.replace(hour=hour, minute=minute))
    assert actions(refresh(store, "cron"))["codex"] == action


@pytest.mark.parametrize("hour,minute,action", [(16, 29, "pinged"), (16, 30, "no_ping_period"), (0, 29, "no_ping_period"), (0, 30, "pinged")])
def test_a_period_that_wraps_midnight_covers_both_sides_of_it(store, accounts, monkeypatch, hour, minute, action):
    # 22:00-06:00 IST: UTC 16:30 is 22:00 IST.
    set_clock(monkeypatch, NOW.replace(hour=hour, minute=minute))
    wrap = NoPingPeriod(start="22:00", end="06:00", timezone="Asia/Kolkata")
    assert actions(refresh(store, "cron", period=wrap))["codex"] == action


@pytest.mark.parametrize("moment,action", [
    (datetime(2026, 11, 27, 7, 0, tzinfo=UTC), "no_ping_period"),   # 02:00 in New York
    (datetime(2026, 11, 27, 15, 0, tzinfo=UTC), "pinged"),          # 10:00 in New York, 20:30 in Kolkata
    (datetime(2026, 11, 1, 6, 30, tzinfo=UTC), "no_ping_period"),   # 01:30 EST, after clocks went back
])
def test_the_period_is_evaluated_in_its_own_timezone_including_daylight_saving(store, accounts, monkeypatch, moment, action):
    set_clock(monkeypatch, moment)
    new_york = NoPingPeriod(start="00:00", end="06:00", timezone="America/New_York")
    assert actions(refresh(store, "cron", period=new_york))["codex"] == action


def test_a_disabled_period_lets_scheduled_runs_ping_at_any_hour(store, accounts, monkeypatch):
    set_clock(monkeypatch, IST_0230)
    assert actions(refresh(store, "cron", period=NoPingPeriod(enabled=False))) == {"antigravity": "pinged", "codex": "pinged"}


def test_manual_runs_bypass_the_no_ping_period(store, accounts, monkeypatch):
    set_clock(monkeypatch, IST_0230)
    assert actions(refresh(store, "manual")) == {"antigravity": "pinged", "codex": "pinged"}


def test_check_runs_never_ping_whatever_the_policy_says(store, accounts):
    assert set(actions(refresh(store, "check")).values()) == {"check_only"}
    accounts.ping.assert_not_called()


@pytest.mark.parametrize("source", ["cron", "manual"])
def test_a_provider_with_pings_off_is_observed_but_not_pinged_on_every_source(store, accounts, source):
    state = refresh(store, source, off=("codex",))
    assert actions(state) == {"antigravity": "pinged", "codex": "ping_disabled"}
    assert accounts.ping.call_count == 1
    codex = next(row for row in state.profiles if row.provider == "codex")
    assert codex.quota is not None and codex.checked_at == NOW
    assert codex.last_ping_attempt_at is None


@pytest.mark.parametrize("source", ["cron", "manual"])
def test_every_provider_off_leaves_a_clean_observation_only_run(store, accounts, source):
    state = refresh(store, source, off=("antigravity", "codex", "claude", "opencode"))
    assert actions(state) == {"antigravity": "ping_disabled", "codex": "ping_disabled"}
    assert state.last_run.status == "ok"
    accounts.ping.assert_not_called()


def test_the_opencode_setting_does_not_affect_providers_that_have_rows(store, accounts):
    assert set(actions(refresh(store, "cron", off=("opencode",))).values()) == {"pinged"}


def test_the_provider_setting_is_reported_before_the_period_and_the_period_before_the_numbers(store, accounts, monkeypatch):
    set_clock(monkeypatch, IST_0230)
    accounts.fetch_numbers.return_value = QuotaNumbers(five_hour=Window(remaining_pct=40), weekly=Window(remaining_pct=1))
    state = refresh(store, "cron", off=("codex",))
    assert actions(state) == {"antigravity": "no_ping_period", "codex": "ping_disabled"}
    manual = refresh(store, "manual", off=("codex",))
    assert actions(manual) == {"antigravity": "weekly_below_3_percent", "codex": "ping_disabled"}


def test_the_numeric_guards_still_apply_to_runs_that_may_ping(store, accounts):
    accounts.fetch_numbers.return_value = QuotaNumbers(five_hour=Window(remaining_pct=60), weekly=Window(remaining_pct=50))
    assert set(actions(refresh(store, "cron")).values()) == {"window_already_started"}
    accounts.ping.assert_not_called()


def test_a_setting_turned_off_during_the_run_is_honored_at_the_ping(store, accounts):
    numbers = accounts.fetch_numbers.return_value
    accounts.fetch_numbers.side_effect = lambda: (store.set_quota_policy(policy(off=("antigravity", "codex"))), numbers)[1]
    state = refresh(store, "cron")
    accounts.ping.assert_not_called()
    # The first row had read the policy before the change, so only the ping reservation stopped it.
    assert actions(state) == {"antigravity": "recent_ping_attempt_or_paused", "codex": "ping_disabled"}
    assert all(row.last_ping_attempt_at is None for row in state.profiles)


def test_reserve_refuses_a_provider_whose_pings_are_off_for_cron_and_manual_runs(store):
    store.set_quota_policy(policy(off=("codex",)))
    for source in ("cron", "manual"):
        run = store.claim_quota_run(source)
        assert store.reserve_quota_ping(run.id, "codex", CARD) is False
        store.finish_quota_run(run)
    assert store.get_quota_state().profiles == []
    run = store.claim_quota_run("manual")
    assert store.reserve_quota_ping(run.id, "claude", CARD) is True


def test_reserve_blocks_cron_inside_the_period_but_never_a_manual_run(store, monkeypatch):
    set_clock(monkeypatch, IST_0230)
    cron = store.claim_quota_run("cron")
    assert store.reserve_quota_ping(cron.id, "codex", CARD) is False
    store.finish_quota_run(cron)
    manual = store.claim_quota_run("manual")
    assert store.reserve_quota_ping(manual.id, "codex", CARD) is True


def test_reserve_still_fences_a_second_ping_within_five_hours(store):
    run = store.claim_quota_run("manual")
    assert store.reserve_quota_ping(run.id, "codex", CARD) is True
    assert store.reserve_quota_ping(run.id, "codex", CARD) is False
