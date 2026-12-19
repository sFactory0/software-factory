"""The OpenCode card inside a Quota Refresher run: the same policy, fencing, and guards as every provider."""

from datetime import datetime, timedelta, timezone

import pytest

from opencode_quota_support import KEY, FakeOpenCode, transport, usage_body
from quota_support import NOW, seed_card, set_clock
from sandbox.quotas import _leases, _models, _opencode, _runner
from sandbox.quotas._models import QuotaState
from sandbox.quotas._policy import NoPingPeriod, PingSettings, QuotaPolicy

pytestmark = pytest.mark.slow_sandbox


FUTURE = (NOW + timedelta(hours=5)).isoformat()
IST_0230 = datetime(2026, 11, 27, 21, 0, tzinfo=timezone.utc)  # Inside the default No-ping Period.
CARD = "card-opencode"  # A stand-in Provider Account id for reservation calls.
REAL_OPENCODE_ACCOUNT = _opencode.OpenCodeAccount  # Captured before the scripted fixture replaces the class.


@pytest.fixture
def opencode(store, signs, scripted, monkeypatch):
    """An OpenCode card whose usage and chat endpoints are scripted; the clock is frozen everywhere.

    `scripted` is requested so that its account mock is in place first, and the real account is restored over it.
    """
    monkeypatch.setattr(_models, "utc_now", lambda: NOW)
    fake = FakeOpenCode()
    seed_card(signs, "opencode", "Go", files={"key": KEY.encode()})
    monkeypatch.setattr(_opencode, "OpenCodeAccount",
                        lambda key, **_: REAL_OPENCODE_ACCOUNT(key, transport=transport(fake)))

    def started(endpoint):
        endpoint.usage = usage_body(rolling=1, resets={"rolling": FUTURE})

    fake.after_ping = started
    return fake


def refresh(store, source, off=(), period=None):
    store.set_quota_policy(QuotaPolicy(ping=PingSettings(**{name: False for name in off}), no_ping=period or NoPingPeriod()))
    return _runner.execute_refresh(store, store.claim_quota_run(source))


def row(state, provider="opencode"):
    return next(r for r in state.profiles if r.provider == provider)


def test_the_row_appears_only_when_an_opencode_card_is_added(store, accounts, caplog):
    with caplog.at_level("INFO", logger="sandbox.quotas._runner"):
        state = refresh(store, "manual")
    assert [r.provider for r in state.profiles] == ["antigravity", "codex"]
    assert "Quota Refresher skipped OpenCode: no Provider Account is added" in caplog.text


def test_the_row_shape_is_a_single_sign_in_row_with_three_windows(store, accounts, opencode):
    opencode.usage = usage_body(rolling=0, weekly=10, monthly=20, resets={"weekly": "2026-11-30T00:00:00Z"})
    state = refresh(store, "check")
    assert [r.provider for r in state.profiles] == ["antigravity", "codex", "opencode"]
    result = row(state)
    assert (result.display_name, result.sign_in_name, result.action, result.error) == ("Go", "Sign-in", "check_only", None)
    assert result.checked_at == NOW and result.reset_pending is False
    assert (result.quota.five_hour.remaining_pct, result.quota.weekly.remaining_pct, result.quota.monthly.remaining_pct) == (100, 90, 80)
    assert result.quota.weekly.reset_at == datetime(2026, 11, 30, tzinfo=timezone.utc)
    dumped = state.model_dump(mode="json")["profiles"]
    assert set(dumped[2]["quota"]) == {"five_hour", "weekly", "monthly"}
    assert dumped[0]["quota"]["monthly"] is None and dumped[1]["quota"]["monthly"] is None


def test_a_removed_opencode_card_is_not_checked(store, signs, opencode):
    signs.remove_account(signs.accounts("opencode")[0]["id"])
    state = refresh(store, "manual")
    assert state.profiles == []
    assert opencode.requests == []


def test_an_unused_window_is_pinged_once_and_the_started_window_is_observed(store, accounts, opencode):
    state = refresh(store, "manual")
    result = row(state)
    assert [(r.method, str(r.url)) for r in opencode.pings] == [("POST", _opencode.CHAT_URL)]
    assert result.action == "pinged" and result.error is None
    assert result.last_ping_at == NOW and result.last_ping_attempt_at == NOW
    assert result.reset_pending is False  # The post-ping read saw the new reset time.
    assert result.quota.five_hour.remaining_pct == 99
    assert result.quota.five_hour.reset_at == NOW + timedelta(hours=5)
    assert state.last_run.status == "ok"


def test_a_ping_that_does_not_start_a_reset_time_keeps_the_row_pending_after_rechecks(store, accounts, opencode):
    opencode.after_ping = None
    result = row(refresh(store, "manual"))
    assert result.action == "pinged" and result.reset_pending is True
    usage_reads = [r for r in opencode.requests if r.method == "GET"]
    assert len(usage_reads) == 2 + len(_runner.RESET_RECHECK_DELAYS)  # Observe, post-ping read, then every follow-up.


@pytest.mark.parametrize("source", ["cron", "manual"])
def test_a_provider_with_pings_off_is_observed_but_never_pinged(store, accounts, opencode, source):
    state = refresh(store, source, off=("opencode",))
    result = row(state)
    assert result.action == "ping_disabled" and result.quota is not None and result.last_ping_attempt_at is None
    assert opencode.pings == []
    assert {r.action for r in state.profiles if r.provider != "opencode"} == {"pinged"}


def test_turning_other_providers_off_does_not_stop_opencode_pings(store, accounts, opencode):
    state = refresh(store, "cron", off=("antigravity", "codex", "claude"))
    assert {r.provider: r.action for r in state.profiles} == {
        "antigravity": "ping_disabled", "codex": "ping_disabled", "opencode": "pinged"}


def test_the_no_ping_period_blocks_scheduled_runs_but_not_manual_ones(store, accounts, opencode, monkeypatch):
    set_clock(monkeypatch, IST_0230)
    scheduled = row(refresh(store, "cron"))
    assert scheduled.action == "no_ping_period" and scheduled.quota is not None and scheduled.last_ping_attempt_at is None
    assert opencode.pings == []
    assert row(refresh(store, "manual")).action == "pinged"
    assert len(opencode.pings) == 1


def test_check_runs_never_ping(store, accounts, opencode):
    assert row(refresh(store, "check")).action == "check_only"
    assert opencode.pings == []


@pytest.mark.parametrize("usage,action", [
    (usage_body(weekly=98), "weekly_below_3_percent"),
    (usage_body(monthly=98), "monthly_below_3_percent"),
    (usage_body(rolling=1), "window_already_started"),
    (usage_body(rolling=0, weekly=97, monthly=97), None),
])
def test_the_numeric_guards_apply_to_the_opencode_windows(store, accounts, opencode, usage, action):
    opencode.usage = usage
    state = refresh(store, "manual")
    assert row(state).action == (action or "pinged")
    assert len(opencode.pings) == (0 if action else 1)


def test_a_rate_limited_window_is_never_pinged(store, accounts, opencode):
    opencode.usage["usage"]["rolling"] = {"status": "rate-limited", "percent": 100, "resetsAt": FUTURE}
    assert row(refresh(store, "manual")).action == "window_already_started"
    opencode.usage = usage_body()
    opencode.usage["usage"]["monthly"] = {"status": "rate-limited", "percent": 10}
    assert row(refresh(store, "manual")).action == "monthly_below_3_percent"
    assert opencode.pings == []


def test_the_five_hour_reservation_fences_a_second_ping_for_the_card(store, accounts, opencode):
    opencode.after_ping = None  # The window still looks unused, as with a delayed usage read.
    first = row(refresh(store, "manual"))
    second = row(refresh(store, "manual"))
    assert (first.action, second.action) == ("pinged", "recent_ping_attempt_or_paused")
    assert len(opencode.pings) == 1


def test_reserve_honors_the_opencode_setting_and_fences_five_hours(store):
    store.set_quota_policy(QuotaPolicy(ping=PingSettings(opencode=False)))
    run = store.claim_quota_run("manual")
    assert store.reserve_quota_ping(run.id, "opencode", CARD) is False
    store.set_quota_policy(QuotaPolicy())
    assert store.reserve_quota_ping(run.id, "opencode", CARD) is True
    assert store.reserve_quota_ping(run.id, "opencode", CARD) is False
    assert store.get_quota_state().profiles[0].provider == "opencode"


@pytest.mark.parametrize("status,message", [
    (401, "OpenCode rejected the API key. Check the OpenCode Sign-in in Settings → Providers."),
    (403, "No active OpenCode Go subscription."),
    (500, "OpenCode is unavailable."),
])
def test_an_unreadable_usage_endpoint_gives_an_error_row_without_numbers_and_the_run_is_partial(store, accounts, opencode, status, message):
    opencode.usage_status = status
    state = refresh(store, "manual")
    result = row(state)
    assert (result.action, result.error, result.quota) == ("error", message, None)
    assert KEY not in result.error
    assert opencode.pings == []
    assert state.last_run.status == "partial"
    assert {r.action for r in state.profiles if r.provider != "opencode"} == {"pinged"}


def test_malformed_usage_data_is_an_error_row_not_a_guess(store, accounts, opencode):
    opencode.usage = {"usage": {"rolling": {"percent": 150}, "weekly": {"percent": 1}, "monthly": {"percent": 1}}}
    result = row(refresh(store, "manual"))
    assert (result.action, result.error, result.quota) == ("error", "OpenCode returned unexpected usage data", None)
    assert opencode.pings == []


@pytest.mark.parametrize("status,message", [
    (429, "OpenCode reports the allowance is exhausted."),
    (403, "No active OpenCode Go subscription."),
    (503, "OpenCode is unavailable."),
])
def test_a_failed_ping_is_an_error_row_that_keeps_its_reservation_and_is_not_retried(store, accounts, opencode, status, message):
    opencode.chat_status = status
    state = refresh(store, "manual")
    result = row(state)
    assert (result.action, result.error, result.quota) == ("error", message, None)
    assert result.last_ping_at is None and result.last_ping_attempt_at == NOW
    assert KEY not in result.error
    assert row(refresh(store, "manual")).action == "recent_ping_attempt_or_paused"
    assert len(opencode.pings) == 1


def test_an_opencode_failure_is_a_run_error_when_it_is_the_only_row(store, opencode):
    opencode.usage_status = 401
    state = refresh(store, "manual")
    assert [r.provider for r in state.profiles] == ["opencode"]
    assert state.last_run.status == "error"


def test_ping_history_is_merged_into_later_observations_of_the_card(store, accounts, opencode):
    pinged = row(refresh(store, "manual"))
    later = row(refresh(store, "check"))
    assert later.action == "check_only"
    assert (later.last_ping_at, later.last_ping_attempt_at) == (pinged.last_ping_at, pinged.last_ping_attempt_at) == (NOW, NOW)
    assert later.quota.monthly is not None


def test_a_card_removed_after_the_run_read_it_is_skipped_with_its_reason_not_a_crash(store, signs, accounts, opencode, monkeypatch):
    real_cards = _leases.cards

    def read_then_remove(signs_, provider):
        found = real_cards(signs_, provider)
        if provider == "opencode":
            for card in found:
                signs_.remove_account(card.id)  # The card goes after the run has read it.
        return found

    monkeypatch.setattr(_leases, "cards", read_then_remove)
    result = row(refresh(store, "manual"))
    assert (result.action, result.skip_reason, result.error, result.quota) == ("skipped", "not_found", None, None)
    assert opencode.requests == []


def test_stored_state_with_an_opencode_row_survives_a_round_trip_through_the_store(store, accounts, opencode):
    refresh(store, "manual")
    loaded = store.get_quota_state()
    assert QuotaState.model_validate_json(loaded.model_dump_json()) == loaded
    assert row(loaded).quota.monthly.remaining_pct == 80


def test_codex_and_antigravity_rows_are_unchanged_without_an_opencode_card(store, accounts):
    state = refresh(store, "manual")
    assert [(r.provider, r.display_name, r.action) for r in state.profiles] == [
        ("antigravity", "custom", "pinged"), ("codex", "Work", "pinged")]
    assert all(r.quota.monthly is None for r in state.profiles)
    assert accounts.ping.call_count == 2
