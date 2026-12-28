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

pytestmark = pytest.mark.slow_sandbox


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
    response = httpx.Response(401, request=httpx.Request("POST", "https://oauth2.googleapis.com/token"),
                              text='{"secret":"sensitive-body"}')
    with patch.object(_antigravity.httpx.Client, "post", return_value=response):
        with pytest.raises(QuotaError) as error:
            _antigravity.AntigravityProfile("refresh-secret").fetch_numbers()
    assert str(error.value) == "Antigravity OAuth token refresh failed"
