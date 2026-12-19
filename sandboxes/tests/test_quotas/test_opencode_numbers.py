"""OpenCode usage body to numbers: percent is used, malformed data fails closed, and the guards cover all three windows."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from opencode_quota_support import KEY, USAGE_URL, account, usage_body, window
from quota_support import NOW
from sandbox.quotas import _antigravity, _claude, _codex, _models, _opencode
from sandbox.quotas._models import QuotaError, QuotaNumbers, QuotaState, Window

pytestmark = pytest.mark.slow_sandbox


UNEXPECTED = "OpenCode returned unexpected usage data"


def body(**windows):
    base = usage_body()
    base["usage"].update(windows)
    return base


def test_rolling_weekly_and_monthly_become_remaining_percentages_and_reset_times():
    numbers = _opencode.parse_numbers(usage_body(rolling=12, weekly=33.3, monthly=99.5, resets={
        "rolling": "2026-11-27T20:00:00Z", "weekly": "2026-11-30T00:00:00+00:00", "monthly": "2026-12-27T05:30:00+05:30"}))
    assert (numbers.five_hour.remaining_pct, numbers.weekly.remaining_pct, numbers.monthly.remaining_pct) == (88, 66.7, 0.5)
    assert numbers.five_hour.reset_at == datetime(2026, 11, 27, 20, 0, tzinfo=timezone.utc)
    assert numbers.weekly.reset_at == datetime(2026, 11, 30, tzinfo=timezone.utc)
    assert numbers.monthly.reset_at == datetime(2026, 12, 27, tzinfo=timezone.utc)


def test_the_extremes_and_absent_reset_times_are_valid():
    unused = _opencode.parse_numbers(usage_body(rolling=0, weekly=0, monthly=0))
    assert unused.five_hour == Window(remaining_pct=100, reset_at=None) and unused.monthly.remaining_pct == 100
    full = _opencode.parse_numbers(body(rolling={"percent": 100, "resetsAt": None}, weekly=window(100), monthly=window(100)))
    assert full.five_hour.remaining_pct == full.weekly.remaining_pct == full.monthly.remaining_pct == 0
    assert full.five_hour.reset_at is None


def test_a_missing_status_counts_as_ok_and_extra_keys_are_ignored():
    numbers = _opencode.parse_numbers(body(rolling={"percent": 40}, extra=window(1)))
    assert numbers.five_hour.remaining_pct == 60


@pytest.mark.parametrize("name", ["rolling", "weekly", "monthly"])
def test_a_rate_limited_window_has_nothing_remaining_whatever_its_percent(name):
    data = usage_body(rolling=10, weekly=10, monthly=10)
    data["usage"][name] = window(10, "2026-11-27T20:00:00Z", status="rate-limited")
    numbers = _opencode.parse_numbers(data)
    limited = {"rolling": numbers.five_hour, "weekly": numbers.weekly, "monthly": numbers.monthly}
    assert limited.pop(name).remaining_pct == 0
    assert all(other.remaining_pct == 90 for other in limited.values())


def test_only_opencode_reports_a_monthly_window():
    assert _opencode.parse_numbers(usage_body()).monthly is not None
    agy = _antigravity.parse_numbers({"groups": [{"displayName": "Gemini", "buckets": [
        {"bucketId": "gemini-5h", "remainingFraction": 1}, {"bucketId": "gemini-weekly", "remainingFraction": 1}]}]})
    claude = _claude.parse_numbers({"five_hour": {"utilization": 0}, "seven_day": {"utilization": 0}})
    codex = _codex.parse_numbers({"rateLimitsByLimitId": {"codex": {"limitId": "codex", "primary": {
        "usedPercent": 0, "windowDurationMins": 300}, "secondary": {"usedPercent": 0, "windowDurationMins": 10080}}}})
    assert [numbers.monthly for numbers in (agy, claude, codex)] == [None, None, None]


@pytest.mark.parametrize("data", [
    None, [], "usage", {}, {"usage": None}, {"usage": []}, {"usage": {}},
    body(rolling=None), body(rolling=[]), body(rolling={}),
    {"usage": {k: v for k, v in usage_body()["usage"].items() if k != "weekly"}},
    {"usage": {k: v for k, v in usage_body()["usage"].items() if k != "monthly"}},  # An unguardable allowance is not observed.
    {"usage": {k: v for k, v in usage_body()["usage"].items() if k != "rolling"}},
])
def test_a_body_without_all_three_valid_windows_is_rejected(data):
    with pytest.raises(QuotaError, match=UNEXPECTED):
        _opencode.parse_numbers(data)


@pytest.mark.parametrize("percent", [None, True, False, "10", [10], {"v": 1}, -0.01, 100.01, -1, 101,
                                     float("nan"), float("inf"), float("-inf")])
def test_percent_must_be_a_real_number_from_0_to_100(percent):
    with pytest.raises(QuotaError, match=UNEXPECTED):
        _opencode.parse_numbers(body(weekly={"status": "ok", "percent": percent}))


def test_a_window_without_percent_is_rejected():
    with pytest.raises(QuotaError, match=UNEXPECTED):
        _opencode.parse_numbers(body(monthly={"status": "ok", "resetsAt": "2026-12-27T00:00:00Z"}))


@pytest.mark.parametrize("status", ["blocked", "", "OK", None, 1, True, ["ok"]])
def test_an_unknown_status_is_rejected_rather_than_guessed(status):
    with pytest.raises(QuotaError, match=UNEXPECTED):
        _opencode.parse_numbers(body(rolling={"status": status, "percent": 5}))


@pytest.mark.parametrize("reset", ["tomorrow", "", "2026-11-27T20:00:00", "2026-11-27", 1796083200, True, 1.5, [], {"at": 1}])
def test_resets_at_must_be_an_iso_timestamp_with_a_timezone_or_absent(reset):
    with pytest.raises(QuotaError, match=UNEXPECTED):
        _opencode.parse_numbers(body(rolling={"status": "ok", "percent": 5, "resetsAt": reset}))


def test_invalid_data_never_leaks_into_the_error():
    with pytest.raises(QuotaError) as error:
        _opencode.parse_numbers(body(weekly={"status": "ok", "percent": f"secret-{KEY}"}))
    assert str(error.value) == UNEXPECTED and error.value.__cause__ is None


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(_models, "utc_now", lambda: NOW)


def numbers(rolling=100, weekly=50, monthly=50, reset=None):
    return QuotaNumbers(five_hour=Window(remaining_pct=rolling, reset_at=reset), weekly=Window(remaining_pct=weekly),
                        monthly=Window(remaining_pct=monthly))


@pytest.mark.parametrize("quota,expected", [
    (numbers(), None),
    (numbers(weekly=3, monthly=3), None),
    (numbers(weekly=2.99), "weekly_below_3_percent"),
    (numbers(monthly=2.99), "monthly_below_3_percent"),
    (numbers(monthly=0), "monthly_below_3_percent"),
    (numbers(weekly=0, monthly=0), "weekly_below_3_percent"),  # Existing precedence: weekly is reported first.
    (numbers(monthly=1, rolling=40), "monthly_below_3_percent"),  # A low allowance outranks a started window.
    (numbers(rolling=99.99), "window_already_started"),
    (numbers(rolling=0), "window_already_started"),  # Rate-limited or exhausted five-hour window.
    (numbers(reset=NOW + timedelta(hours=1)), "window_already_started"),
    (numbers(reset=NOW + timedelta(hours=4, minutes=58, seconds=1)), None),
    (numbers(reset=NOW - timedelta(minutes=1)), None),
])
def test_ping_guards_cover_the_weekly_and_monthly_allowances_and_a_started_window(clock, quota, expected):
    assert _models.ping_skip_reason(quota) == expected


def test_a_provider_without_a_monthly_window_is_guarded_exactly_as_before(clock):
    quota = QuotaNumbers(five_hour=Window(remaining_pct=100), weekly=Window(remaining_pct=50))
    assert _models.ping_skip_reason(quota) is None
    low = quota.model_copy(update={"weekly": Window(remaining_pct=1)})
    assert _models.ping_skip_reason(low) == "weekly_below_3_percent"


def test_state_stored_before_the_monthly_window_existed_still_loads():
    legacy = {"profiles": [{"provider": "codex", "profile": "B", "action": "pinged", "quota": {
        "five_hour": {"remaining_pct": 100, "reset_at": None}, "weekly": {"remaining_pct": 90, "reset_at": None}}}]}
    state = QuotaState.model_validate(legacy)
    assert state.profiles[0].quota.monthly is None
    assert state.model_dump(mode="json")["profiles"][0]["quota"]["monthly"] is None


def test_fetch_numbers_reads_the_usage_endpoint_with_the_key():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=usage_body(rolling=25, weekly=10, monthly=5))

    quota = account(handler).fetch_numbers()
    assert (quota.five_hour.remaining_pct, quota.weekly.remaining_pct, quota.monthly.remaining_pct) == (75, 90, 95)
    request = seen[0]
    assert request.method == "GET" and str(request.url) == USAGE_URL
    assert request.headers["authorization"] == f"Bearer {KEY}"


@pytest.mark.parametrize("response,message", [
    (httpx.Response(401, json={"error": KEY}), "OpenCode rejected the API key. Check the OpenCode Sign-in in Settings → Providers."),
    (httpx.Response(403, text=KEY), "No active OpenCode Go subscription."),
    (httpx.Response(500, text=KEY), "OpenCode is unavailable."),
    (httpx.Response(429, text=KEY), "OpenCode is unavailable."),
    (httpx.Response(200, text=f"<html>{KEY}</html>"), "OpenCode is unavailable."),
    (httpx.Response(200, json={"usage": {"rolling": {"percent": 101}, "weekly": {"percent": 1}, "monthly": {"percent": 1}}}), UNEXPECTED),
    (httpx.Response(200, json={"usage": {"rolling": {"percent": 1}}}), UNEXPECTED),
])
def test_usage_failures_are_mapped_to_fixed_messages_without_the_key_or_body(response, message):
    with pytest.raises(QuotaError) as error:
        account(lambda request: response).fetch_numbers()
    assert str(error.value) == message
    assert KEY not in str(error.value) and KEY not in repr(error.value)


def test_a_network_failure_is_unavailable_and_hides_the_key():
    def handler(request):
        raise httpx.ConnectError(f"cannot connect with {KEY}", request=request)

    with pytest.raises(QuotaError) as error:
        account(handler).fetch_numbers()
    assert str(error.value) == "OpenCode is unavailable."
    assert error.value.__cause__ is None and error.value.__suppress_context__
