"""Claude quota parsing, isolated ping, and the refresher's check on a leased Claude card."""

from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from quota_support import seed_card, synthetic_blobs
from sandbox.quotas import _claude, _runner
from sandbox.quotas._models import QuotaError, QuotaNumbers, Window

pytestmark = pytest.mark.slow_sandbox


def payload(five=20, weekly=40):
    return {"five_hour": {"utilization": five, "resets_at": "2026-11-30T01:02:03Z"},
            "seven_day": {"utilization": weekly, "resets_at": None}}


def test_parse_utilization_and_reset_windows():
    numbers = _claude.parse_numbers(payload())
    assert numbers.five_hour.remaining_pct == 80
    assert numbers.five_hour.reset_at.isoformat() == "2026-11-30T01:02:03+00:00"
    assert numbers.weekly.remaining_pct == 60
    assert numbers.weekly.reset_at is None


@pytest.mark.parametrize("data", [None, {}, {"five_hour": {}, "seven_day": {"utilization": 0}},
    {"five_hour": {"utilization": True}, "seven_day": {"utilization": 0}},
    {"five_hour": {"utilization": 101}, "seven_day": {"utilization": 0}},
    {"five_hour": {"utilization": 0, "resets_at": "tomorrow"}, "seven_day": {"utilization": 0}}])
def test_invalid_or_missing_quota_schema_fails_closed(data):
    with pytest.raises(QuotaError, match="valid, separate"):
        _claude.parse_numbers(data)


@pytest.mark.parametrize("status,message", [(429, "rate limited"), (401, "not signed in"), (403, "not signed in")])
def test_usage_http_errors_are_sanitized(status, message):
    account = _claude.ClaudeQuotaProfile(b'{"claudeAiOauth":{"accessToken":"secret","expiresAt":9999999999999}}')
    response = httpx.Response(status, request=httpx.Request("GET", _claude.USAGE_URL), text="private body")
    with patch.object(_claude.httpx, "get", return_value=response):
        with pytest.raises(QuotaError, match=message) as error:
            account.fetch_numbers()
    assert "private body" not in str(error.value)


def test_expiring_token_refreshes_before_usage_request(monkeypatch):
    old = b'{"claudeAiOauth":{"accessToken":"old","expiresAt":0}}'
    new = b'{"claudeAiOauth":{"accessToken":"fresh","expiresAt":9999999999999}}'
    account = _claude.ClaudeQuotaProfile(old)
    response = httpx.Response(200, request=httpx.Request("GET", _claude.USAGE_URL), json=payload())
    with patch.object(_claude, "refresh_credentials", return_value=new) as refresh, \
         patch.object(_claude.httpx, "get", return_value=response) as get:
        account.fetch_numbers()
    refresh.assert_called_once_with(old)
    assert get.call_args.kwargs["headers"]["Authorization"] == "Bearer fresh"
    assert account.latest_creds == new


def test_ping_uses_haiku_and_only_temporary_profile_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-leak")
    account = _claude.ClaudeQuotaProfile(b'{"creds":1}', b'{"config":1}')
    with patch.object(_claude.shutil, "which", return_value="/usr/bin/claude"), \
         patch.object(_claude.subprocess, "run") as run:
        run.return_value.returncode = 0
        account.ping()
    args = run.call_args
    assert args.args[0] == ["claude", "-p", "ping", "--model", "haiku", "--no-session-persistence", "--tools", ""]
    assert "ANTHROPIC_API_KEY" not in args.kwargs["env"]
    assert args.kwargs["env"]["HOME"] == args.kwargs["env"]["CLAUDE_CONFIG_DIR"]
    assert not Path(args.kwargs["env"]["HOME"]).exists()


def test_a_claude_card_is_checked_on_its_leased_credentials_and_configuration(store, signs, scripted):
    original = synthetic_blobs("claude")
    seed_card(signs, "codex", "Work", identity="work@example.test")
    seed_card(signs, "claude", "Main", identity="main@example.test")
    state = _runner.execute_refresh(store, store.claim_quota_run("check"))
    assert state.last_run.status == "ok"
    assert [(row.provider, row.display_name, row.action) for row in state.profiles] == [
        ("codex", "Work", "check_only"), ("claude", "Main", "check_only"),
    ]
    assert state.profiles[1].quota == QuotaNumbers(five_hour=Window(remaining_pct=100), weekly=Window(remaining_pct=50))
    assert scripted.constructed("claude") == [(original[".credentials.json"], original[".claude.json"])]
    scripted.mocks["claude"].fetch_numbers.assert_called_once()
    scripted.mocks["claude"].ping.assert_not_called()
