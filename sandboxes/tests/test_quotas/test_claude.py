"""Claude B quota parsing, isolated ping, and reservation lifecycle."""

from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

from sandbox.quotas import _claude, _runner
from sandbox.quotas._models import QuotaError, QuotaNumbers, Window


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


def test_rotated_credentials_publish_even_when_quota_operation_fails(monkeypatch):
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "profiles")
    store = MagicMock()
    store.claude_profile_operation.return_value = {"token": "lease", "profile": None,
        "environment": "main", "prefix": "profiles", "volume_id": "volume-b"}
    volume = MagicMock(object_id="volume-b")
    volume.read_file.side_effect = [[b'{"claudeAiOauth":{"accessToken":"old"}}'], FileNotFoundError()]
    with patch.object(_claude.modal.Volume, "from_name", return_value=volume), \
         patch("sandbox.claude_profiles._owner_state", return_value=("available", None)):
        with pytest.raises(RuntimeError):
            with _claude.open_profile(store) as account:
                account.latest_creds = b'{"claudeAiOauth":{"accessToken":"rotated"}}'
                raise RuntimeError("quota failed")
    ops = [call.args[0] for call in store.claude_profile_operation.call_args_list]
    assert ops == ["quota_claim", "quota_publish", "quota_release"]
    publish = store.claude_profile_operation.call_args_list[1]
    assert publish.kwargs["credentials"] == b'{"claudeAiOauth":{"accessToken":"rotated"}}'
    assert store.claude_profile_operation.call_args_list[-1].kwargs["token"] == "lease"


def test_runner_dispatches_claude_when_profile_volume_configured(monkeypatch):
    from sandbox.quotas._models import Run
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "profiles")
    store = MagicMock()
    run = Run(id="r", source="check", started_at=datetime.now(timezone.utc))
    state = SimpleNamespace(active_run=run, enabled=True, profiles=[])
    store.get_quota_state.return_value = state
    store.finish_quota_run.side_effect = lambda run: run
    monkeypatch.setattr(_runner._antigravity, "configured_profiles", lambda: [])
    quota = QuotaNumbers(five_hour=Window(remaining_pct=100), weekly=Window(remaining_pct=90))
    codex = MagicMock()
    codex.fetch_numbers.return_value = quota
    claude = MagicMock()
    claude.fetch_numbers.return_value = quota
    monkeypatch.setattr(_runner._codex, "open_profile", lambda _: nullcontext(codex))
    monkeypatch.setattr(_runner._claude, "open_profile", lambda _: nullcontext(claude))
    result = _runner.execute_refresh(store, run)
    assert result.status == "ok"
    assert [(row.provider, row.profile, row.action) for row in result.profiles] == [
        ("codex", "B", "check_only"), ("claude", "B", "check_only"),
    ]
    assert result.profiles[1].quota == quota
    claude.fetch_numbers.assert_called_once()
    claude.ping.assert_not_called()

