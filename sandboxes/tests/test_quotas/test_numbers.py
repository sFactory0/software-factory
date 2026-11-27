"""Strict provider numbers: missing weekly data must never become an eligible ping."""

from datetime import datetime, timedelta, timezone

import pytest

from sandbox.quotas import _antigravity, _codex, _models

NOW = datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc)


def summary():
    return {"groups": [{"displayName": "Gemini", "buckets": [
        {"bucketId": "gemini-5h", "remainingFraction": 1, "resetTime": None},
        {"bucketId": "gemini-weekly", "remainingFraction": .1, "resetTime": "2026-12-01T00:00:00Z"},
    ]}]}


def codex():
    return {"rateLimitsByLimitId": {"codex": {
        "limitId": "codex",
        "primary": {"usedPercent": 0, "windowDurationMins": 300, "resetsAt": None},
        "secondary": {"usedPercent": 90, "windowDurationMins": 10080, "resetsAt": 1796083200},
    }}}


def test_separate_numbers_from_both_providers():
    ag = _antigravity.parse_numbers(summary())
    cx = _codex.parse_numbers(codex())
    assert ag.five_hour.remaining_pct == cx.five_hour.remaining_pct == 100
    assert ag.weekly.remaining_pct == cx.weekly.remaining_pct == 10


@pytest.mark.parametrize("bad", [None, True, "100", -1, 1.01, float("nan"), float("inf")])
def test_antigravity_rejects_invalid_percentage(bad):
    data = summary()
    data["groups"][0]["buckets"][0]["remainingFraction"] = bad
    with pytest.raises(_models.QuotaError):
        _antigravity.parse_numbers(data)


def test_no_weekly_fallback_and_no_model_catalog_fallback():
    data = summary()
    data["groups"][0]["buckets"].pop(0)
    with pytest.raises(_models.QuotaError):
        _antigravity.parse_numbers(data)
    with pytest.raises(_models.QuotaError):
        _antigravity.parse_numbers({"models": {}})


@pytest.mark.parametrize("field,bad", [("usedPercent", True), ("usedPercent", "0"),
    ("usedPercent", float("nan")), ("windowDurationMins", 15), ("resetsAt", "soon")])
def test_codex_rejects_unknown_or_malformed_window(field, bad):
    data = codex()
    data["rateLimitsByLimitId"]["codex"]["primary"][field] = bad
    with pytest.raises(_models.QuotaError):
        _codex.parse_numbers(data)


def test_codex_uses_codex_bucket_and_recognizes_swapped_windows():
    data = codex()
    bucket = data["rateLimitsByLimitId"]["codex"]
    bucket["primary"], bucket["secondary"] = bucket["secondary"], bucket["primary"]
    assert _codex.parse_numbers(data).five_hour.remaining_pct == 100
    data["rateLimitsByLimitId"] = {"other-model": bucket}
    with pytest.raises(_models.QuotaError):
        _codex.parse_numbers(data)


@pytest.mark.parametrize("remaining,week,seconds,expected", [
    (100, 3, None, None), (100, 2.99, None, "weekly_below_3_percent"),
    (99.99, 50, None, "window_already_started"), (100, 50, -1, None),
    (100, 50, 0, None), (100, 50, 60, "window_already_started"),
    (100, 50, 17880, "window_already_started"), (100, 50, 17881, None),
])
def test_eligibility_boundaries(monkeypatch, remaining, week, seconds, expected):
    monkeypatch.setattr(_models, "utc_now", lambda: NOW)
    quota = _models.QuotaNumbers(
        five_hour=_models.Window(remaining_pct=remaining, reset_at=NOW + timedelta(seconds=seconds) if seconds is not None else None),
        weekly=_models.Window(remaining_pct=week),
    )
    assert _models.ping_skip_reason(quota) == expected


def test_dynamic_profile_discovery_and_invalid_configuration(monkeypatch):
    monkeypatch.setenv("ANTIGRAVITY_TOKENS", '[{"name":"custom","token":"secret"},"other"]')
    assert _antigravity.configured_profiles() == [("custom", "secret"), ("Account 2", "other")]
    monkeypatch.setenv("ANTIGRAVITY_TOKENS", '[{"name":"custom"}]')
    with pytest.raises(_models.QuotaError):
        _antigravity.configured_profiles()
