"""Quota Refresher settings: validation, the no-ping period, the due rule, and audit summaries."""

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from sandbox.quotas._policy import NoPingPeriod, PingSettings, QuotaPolicy, describe_policy_change

pytestmark = pytest.mark.slow_sandbox


UTC = timezone.utc
T0 = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


def period(start="00:00", end="06:00", zone="Asia/Kolkata", enabled=True):
    return NoPingPeriod(enabled=enabled, start=start, end=end, timezone=zone)


def test_defaults_match_the_documented_policy():
    assert QuotaPolicy().model_dump() == {
        "ping": {"antigravity": True, "codex": True, "claude": True, "opencode": True},
        "interval_minutes": 30,
        "no_ping": {"enabled": True, "start": "00:00", "end": "06:00", "timezone": "Asia/Kolkata"},
    }


@pytest.mark.parametrize("minutes", [5, 30, 360])
def test_interval_accepts_multiples_of_5_from_5_to_360(minutes):
    assert QuotaPolicy(interval_minutes=minutes).interval_minutes == minutes


@pytest.mark.parametrize("minutes", [7, 4, 365, 0, -5, 361, 30.0, 30.5, "30", True, None])
def test_interval_that_is_not_a_strict_int_multiple_of_5_in_range_is_rejected(minutes):
    with pytest.raises(ValidationError, match="Must be a multiple of 5 between 5 and 360|valid integer"):
        QuotaPolicy(interval_minutes=minutes)


@pytest.mark.parametrize("value", ["00:00", "06:30", "23:59", "12:05"])
def test_clock_times_accept_hh_mm(value):
    assert period(start=value, end="12:34" if value != "12:34" else "12:35").start == value


@pytest.mark.parametrize("value", ["24:00", "6:00", "06:60", "0600", "06:00:00", "06:00\n", "", "ab:cd", "٠٦:٠٠", None, 600])
def test_clock_times_reject_other_formats(value):
    with pytest.raises(ValidationError):
        period(start=value)
    with pytest.raises(ValidationError):
        period(end=value)


@pytest.mark.parametrize("zone", ["UTC", "Asia/Kolkata", "America/New_York", "Europe/London", "Australia/Lord_Howe"])
def test_real_iana_zones_are_accepted(zone):
    assert period(zone=zone).timezone == zone


@pytest.mark.parametrize("zone", ["", "Mars/Olympus", "IST", "../etc/passwd", "/etc/localtime", "America", None, 5])
def test_unknown_zones_are_rejected(zone):
    with pytest.raises(ValidationError):
        period(zone=zone)


def test_equal_start_and_end_are_only_valid_while_the_period_is_off():
    with pytest.raises(ValidationError, match="must differ"):
        period(start="06:00", end="06:00")
    assert period(start="06:00", end="06:00", enabled=False).enabled is False


@pytest.mark.parametrize("flag", [1, 0, "true", "yes", None])
def test_toggles_must_be_real_booleans(flag):
    with pytest.raises(ValidationError):
        PingSettings(codex=flag)
    with pytest.raises(ValidationError):
        period(enabled=flag)


def test_unknown_fields_are_rejected_instead_of_silently_defaulted():
    with pytest.raises(ValidationError):
        QuotaPolicy.model_validate({"ping": {"codx": False}})
    with pytest.raises(ValidationError):
        QuotaPolicy.model_validate({"interval": 60})


def test_ping_allowed_follows_each_provider_and_refuses_unknown_ones():
    policy = QuotaPolicy(ping=PingSettings(codex=False))
    assert [policy.ping_allowed(name) for name in ("antigravity", "codex", "claude", "opencode")] == [True, False, True, True]
    assert policy.ping_allowed("gemini") is False


def at(zone, hour, minute=0, day=27, month=11):
    """A UTC instant whose local wall clock in `zone` reads hour:minute on the given day."""
    from zoneinfo import ZoneInfo
    return datetime(2026, month, day, hour, minute, tzinfo=ZoneInfo(zone)).astimezone(UTC)


@pytest.mark.parametrize("hour,minute,inside", [(23, 59, False), (0, 0, True), (3, 30, True), (5, 59, True), (6, 0, False), (12, 0, False)])
def test_default_period_covers_00_00_to_06_00_ist_with_an_exclusive_end(hour, minute, inside):
    assert period().contains(at("Asia/Kolkata", hour, minute)) is inside


@pytest.mark.parametrize("hour,minute,inside", [(21, 59, False), (22, 0, True), (23, 59, True), (0, 0, True), (5, 59, True), (6, 0, False), (14, 0, False)])
def test_a_period_may_wrap_midnight(hour, minute, inside):
    assert period(start="22:00", end="06:00").contains(at("Asia/Kolkata", hour, minute)) is inside


@pytest.mark.parametrize("zone,hour,inside", [("America/New_York", 1, True), ("America/New_York", 7, False), ("UTC", 1, True), ("Pacific/Auckland", 5, True), ("Pacific/Auckland", 6, False)])
def test_the_period_is_read_in_its_own_timezone(zone, hour, inside):
    assert period(zone=zone).contains(at(zone, hour, 30)) is inside


def test_the_same_instant_is_inside_for_one_zone_and_outside_for_another():
    moment = at("Asia/Kolkata", 3)
    assert period(zone="Asia/Kolkata").contains(moment) is True
    assert period(zone="America/New_York").contains(moment) is False


def test_a_disabled_period_never_contains_anything():
    assert period(enabled=False).contains(at("Asia/Kolkata", 3)) is False


def test_the_period_follows_the_local_wall_clock_across_daylight_saving_time():
    # New York leaves daylight time on 2026-11-01: 01:30 happens twice and 00:00-06:00 stays the same wall-clock window.
    new_york = period(zone="America/New_York")
    assert new_york.contains(datetime(2026, 11, 1, 5, 30, tzinfo=UTC))   # 01:30 EDT, first pass
    assert new_york.contains(datetime(2026, 11, 1, 6, 30, tzinfo=UTC))   # 01:30 EST, second pass
    assert new_york.contains(datetime(2026, 11, 1, 10, 59, tzinfo=UTC))  # 05:59 EST
    assert not new_york.contains(datetime(2026, 11, 1, 11, 0, tzinfo=UTC))  # 06:00 EST
    # Before the shift the same window is 04:00-10:00 UTC.
    assert new_york.contains(datetime(2026, 10, 31, 4, 0, tzinfo=UTC))   # 00:00 EDT
    assert not new_york.contains(datetime(2026, 10, 31, 3, 59, tzinfo=UTC))  # 23:59 EDT the night before


def test_a_period_inside_a_spring_forward_gap_is_skipped_that_day_without_error():
    # 02:00-03:00 does not exist in New York on 2026-03-08; it still applies on every other day.
    gap = period(start="02:00", end="03:00", zone="America/New_York")
    assert not gap.contains(datetime(2026, 3, 8, 7, 30, tzinfo=UTC))   # 03:30 EDT
    assert gap.contains(datetime(2026, 3, 9, 6, 30, tzinfo=UTC))       # 02:30 EDT


def test_the_first_scheduled_run_is_always_due_and_has_no_next_time():
    policy = QuotaPolicy()
    assert policy.scheduled_run_due(None, T0) is True
    assert policy.next_scheduled_at(None) is None


@pytest.mark.parametrize("elapsed,due", [
    (timedelta(minutes=30), True),
    (timedelta(minutes=30, seconds=1), True),
    (timedelta(minutes=28, seconds=30), True),      # exactly the 90 second tolerance
    (timedelta(minutes=28, seconds=29), False),     # just below it
    (timedelta(minutes=5), False),
    (timedelta(0), False),
])
def test_a_scheduled_run_is_due_one_interval_minus_90_seconds_after_the_last(elapsed, due):
    assert QuotaPolicy(interval_minutes=30).scheduled_run_due(T0, T0 + elapsed) is due


def test_the_tolerance_never_makes_the_shortest_interval_run_on_every_tick():
    policy = QuotaPolicy(interval_minutes=5)
    assert policy.scheduled_run_due(T0, T0 + timedelta(minutes=3, seconds=29)) is False
    assert policy.scheduled_run_due(T0, T0 + timedelta(minutes=3, seconds=30)) is True


def test_a_last_run_in_the_future_after_a_clock_correction_does_not_block_scheduling():
    assert QuotaPolicy().scheduled_run_due(T0 + timedelta(hours=5), T0) is True


def test_the_next_time_is_one_interval_after_the_last_run():
    assert QuotaPolicy(interval_minutes=45).next_scheduled_at(T0) == T0 + timedelta(minutes=45)


def test_summaries_list_what_changed_in_a_stable_order():
    base = QuotaPolicy()
    assert describe_policy_change(base, base) == ""
    assert describe_policy_change(base, base.model_copy(update={"interval_minutes": 60})) == "interval 60 min"
    changed = QuotaPolicy(ping=PingSettings(codex=False, opencode=False), interval_minutes=60)
    assert describe_policy_change(base, changed) == "Codex pings off; OpenCode pings off; interval 60 min"
    assert describe_policy_change(changed, base) == "Codex pings on; OpenCode pings on; interval 30 min"


def test_summaries_describe_the_no_ping_period():
    base = QuotaPolicy()
    off = QuotaPolicy(no_ping=period(enabled=False))
    assert describe_policy_change(base, off) == "No-ping period off"
    assert describe_policy_change(off, base) == "No-ping period on (00:00-06:00 Asia/Kolkata)"
    moved = QuotaPolicy(no_ping=period(start="22:00", zone="UTC"))
    assert describe_policy_change(base, moved) == "No-ping period 22:00-06:00 UTC"
    off_and_moved = QuotaPolicy(no_ping=period(start="22:00", enabled=False))
    assert describe_policy_change(off, off_and_moved) == "No-ping period 22:00-06:00 Asia/Kolkata (off)"
