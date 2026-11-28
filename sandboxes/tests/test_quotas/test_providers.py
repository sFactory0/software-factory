"""Provider boundaries: credential isolation, native commands, and sanitized failures."""

import io
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest

from sandbox.quotas import _antigravity, _codex
from sandbox.quotas._models import QuotaError


@pytest.mark.parametrize("state", ["in use", "unknown"])
def test_reserved_profile_cannot_be_used_while_old_owner_remains(monkeypatch, state):
    monkeypatch.setenv("CODEX_PROFILE_VOLUME_PREFIX", "profiles")
    store = MagicMock()
    store.codex_profile_operation.return_value = {"token": "quota-token", "profile": None,
        "environment": "main", "prefix": "profiles", "volume_id": "volume-b"}
    volume = MagicMock()
    volume.object_id = "volume-b"
    with patch.object(_codex.modal.Volume, "from_name", return_value=volume) as lookup, \
         patch.object(_codex, "_owner_state", return_value=(state, "old-sandbox")):
        with pytest.raises(QuotaError, match="owner"):
            with _codex.open_profile(store):
                pytest.fail("Profile B was yielded while attached")
    lookup.assert_called_once_with("profiles-b", version=2, client=None, environment_name="main")
    volume.read_file.assert_not_called()


def test_only_auth_is_copied_and_native_rotated_credentials_survive_errors(monkeypatch):
    monkeypatch.setenv("CODEX_PROFILE_VOLUME_PREFIX", "profiles")
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-inherit")
    store = MagicMock()
    store.codex_profile_operation.return_value = {"token": "quota-token", "profile": None,
        "environment": "main", "prefix": "profiles", "volume_id": "volume-b"}
    volume = MagicMock()
    volume.object_id = "volume-b"
    volume.read_file.return_value = [b'{"tokens":{"access_token":"old"}}']
    with patch.object(_codex.modal.Volume, "from_name", return_value=volume), \
         patch.object(_codex, "_owner_state", return_value=("available", None)):
        with pytest.raises(QuotaError):
            with _codex.open_profile(store) as account:
                assert "OPENAI_API_KEY" not in account.env
                assert list(account.home.iterdir()) == [account.home / "auth.json"]
                assert account.home.joinpath("auth.json").stat().st_mode & 0o777 == 0o600
                account.home.joinpath("auth.json").write_text('{"tokens":{"access_token":"new"}}')
                raise QuotaError("Read failed after token rotation")
    published = next(call for call in store.codex_profile_operation.call_args_list if call.args[0] == "quota_publish")
    assert json.loads(published.kwargs["auth"])["tokens"]["access_token"] == "new"
    volume.batch_upload.assert_not_called()


def test_native_rpc_initialization_and_limit_read(tmp_path):
    cli = tmp_path / "codex"
    cli.write_text('''#!/usr/bin/env python3
import json, sys
for line in sys.stdin:
    data=json.loads(line)
    if data['method']=='initialize':
        assert data['params']['clientInfo']['name']=='factory_quota_refresher'
        print(json.dumps({'id':0,'result':{}}),flush=True)
    elif data['method']=='account/rateLimits/read':
        print(json.dumps({'method':'account/updated','params':{}}),flush=True)
        print(json.dumps({'id':1,'result':{'rateLimits':{'limitId':'codex'}}}),flush=True)
''')
    cli.chmod(0o755)
    result = _codex.read_rate_limits({"PATH": str(tmp_path) + os.pathsep + os.environ["PATH"]}, tmp_path)
    assert result == {"rateLimits": {"limitId": "codex"}}


def test_codex_ping_is_ephemeral_and_has_no_custom_model(tmp_path):
    account = _codex.CodexProfile(tmp_path)
    with patch.object(_codex.subprocess, "run") as run:
        run.return_value.returncode = 0
        account.ping()
    command = run.call_args.args[0]
    assert command[:2] == ["codex", "exec"]
    assert "--ephemeral" in command
    assert "--model" not in command


def test_antigravity_ping_uses_hydrogen_low_and_disables_updater():
    account = _antigravity.AntigravityProfile("refresh-secret")
    account.token = "access-secret"
    with patch.object(_antigravity.subprocess, "run") as run:
        run.return_value.returncode = 0
        account.ping()
    args = run.call_args
    assert args.args[0][:3] == ["antigravity", "--model", "gemini-4-hydrogen-low"]
    assert args.kwargs["env"]["AGY_CLI_DISABLE_AUTO_UPDATE"] == "1"
    assert "refresh-secret" not in repr(args)
    assert "access-secret" not in repr(args)
    assert not Path(args.kwargs["env"]["HOME"]).exists()


def test_http_failures_never_expose_credentials_or_response_body(monkeypatch):
    monkeypatch.setenv("ANTIGRAVITY_CLIENT_ID", "client")
    monkeypatch.setenv("ANTIGRAVITY_CLIENT_SECRET", "private-client-secret")
    response = httpx.Response(401, request=httpx.Request("POST", "https://oauth2.googleapis.com/token"),
                              text='{"secret":"sensitive-body"}')
    with patch.object(_antigravity.httpx.Client, "post", return_value=response):
        with pytest.raises(QuotaError) as error:
            _antigravity.AntigravityProfile("refresh-secret").fetch_numbers()
    assert str(error.value) == "Antigravity OAuth token refresh failed"
