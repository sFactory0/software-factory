"""Credential boundaries for remote T3 management and filesystem clones."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock, patch

import modal
import pytest

from sandbox._t3_snapshot import RESET_CONNECT_IDENTITY, snapshot_startup_args
from sandbox.t3_connect._sandbox import SandboxAccessError, SandboxAdapter, _DESCRIBE, _MANAGE
from shared.image import LEGACY_REMOTE_STARTUP_SCRIPT, REMOTE_STARTUP_SCRIPT

pytestmark = pytest.mark.slow_sandbox


def test_clone_resets_connect_credentials_but_preserves_provider_and_conversations(tmp_path):
    base = tmp_path / "t3"
    state = base / "userdata"
    secrets = state / "secrets"
    secrets.mkdir(parents=True)
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    for name in ("environment-id", "environment-id.recovery", "server-runtime.json", "statev2.sqlite"):
        (state / name).write_text("source")
    for name in ("cloud-link-ed25519-key-pair.bin", "cloud-relay-environment-credential.bin",
                 "cloud-cli-desired-link.bin", "cloud-cli-oauth-token.bin", "provider-token.bin"):
        (secrets / name).write_text("source credential")
    (base / "public_url").write_text("https://source.example")
    (temporary / "t3-pairing.json").write_text("source pairing")
    subprocess.run([sys.executable, "-c", RESET_CONNECT_IDENTITY, str(base), str(temporary)], check=True)
    assert not (state / "environment-id").exists()
    assert not list(secrets.glob("cloud-*.bin"))
    assert (secrets / "provider-token.bin").read_text() == "source credential"
    assert (state / "statev2.sqlite").read_text() == "source"
    assert not (base / "public_url").exists()
    assert not (temporary / "t3-pairing.json").exists()


def test_snapshot_command_resets_before_even_legacy_startup_and_does_not_interpolate_branch():
    branch = 'feature/$(touch /tmp/should-not-run)'
    args = snapshot_startup_args(branch, REMOTE_STARTUP_SCRIPT, LEGACY_REMOTE_STARTUP_SCRIPT)
    assert args[:2] == ("bash", "-c")
    assert args[-3:] == (REMOTE_STARTUP_SCRIPT, LEGACY_REMOTE_STARTUP_SCRIPT, branch)
    assert branch not in args[2]
    assert '&& for candidate in "$2" "$3"; do' in args[2]
    assert 'exec bash "$candidate" "$4"' in args[2]


@pytest.mark.parametrize("operation,scope", [("proof", "relay:configure"),
                                             ("config", "relay:configure"),
                                             ("unlink", "relay:write")])
@pytest.mark.parametrize("runtime_present", [True, False])
def test_remote_management_issues_only_required_scope_and_revokes_it(operation, scope, runtime_present, monkeypatch):
    issue = subprocess.CompletedProcess([], 0, json.dumps({"sessionId": "session-1", "token": "SCOPED_SECRET"}))
    opener = MagicMock()
    response = opener.open.return_value.__enter__.return_value
    response.read.return_value = json.dumps("signed-proof" if operation == "proof" else {"ok": True}).encode()
    output = io.StringIO()
    payload = {"environmentCredential": "ENVIRONMENT_SECRET"}
    monkeypatch.setenv("T3_PORT", "4100")
    def read_runtime(*args, **kwargs):
        if not runtime_present:
            raise FileNotFoundError()
        return '{"port": 4100}'
    with patch("sys.argv", ["manage", "/root/.t3", operation]), patch("sys.stdin", io.StringIO(json.dumps(payload))), \
         patch.object(Path, "read_text", side_effect=read_runtime), \
         patch("subprocess.run", return_value=issue) as run, \
         patch("urllib.request.build_opener", return_value=opener), redirect_stdout(output):
        exec(compile(_MANAGE, "remote-manage", "exec"), {})
    args = run.call_args_list[0].args[0]
    assert args[args.index("--scope") + 1] == scope
    assert args[args.index("--ttl") + 1] == "2m"
    assert run.call_args_list[-1].args[0][1:5] == ["auth", "session", "revoke", "session-1"]
    request = opener.open.call_args.args[0]
    assert request.full_url.startswith("http://127.0.0.1:4100/api/connect/")
    assert request.get_header("Authorization") == "Bearer SCOPED_SECRET"
    assert "SECRET" not in output.getvalue()


def test_runtime_discovery_supports_foreground_server_without_runtime_file(monkeypatch):
    monkeypatch.setenv("T3_PORT", "4100")
    def read_path(path, *args, **kwargs):
        if path.name == "environment-id":
            return "sandbox-environment-1"
        raise FileNotFoundError()
    output = io.StringIO()
    with patch("sys.argv", ["describe", "/root/.t3"]), patch.object(Path, "read_text", new=read_path), redirect_stdout(output):
        exec(compile(_DESCRIBE, "describe-runtime", "exec"), {})
    assert json.loads(output.getvalue())["environment_id"] == "sandbox-environment-1"
    assert json.loads(output.getvalue())["port"] == 4100


def test_remote_failure_redacts_provider_output_and_still_revokes_session():
    output, errors = io.StringIO(), io.StringIO()
    issue = subprocess.CompletedProcess([], 0, '{"sessionId":"session-1","token":"SCOPED_SECRET"}')
    opener = MagicMock()
    opener.open.side_effect = RuntimeError("upstream contained SCOPED_SECRET and ENVIRONMENT_SECRET")
    with patch("sys.argv", ["manage", "/root/.t3", "config"]), patch("sys.stdin", io.StringIO("{}")), \
         patch.object(Path, "read_text", return_value='{"port":4100}'), \
         patch("subprocess.run", return_value=issue) as run, \
         patch("urllib.request.build_opener", return_value=opener), \
         redirect_stdout(output), redirect_stderr(errors), pytest.raises(SystemExit):
        exec(compile(_MANAGE, "remote-manage", "exec"), {})
    assert "SECRET" not in output.getvalue() + errors.getvalue()
    assert run.call_count == 2


def test_relay_configuration_goes_over_stdin_not_process_arguments():
    sb = MagicMock()
    sb.exec.return_value.stdout.read.return_value = '{"ok":true}'
    sb.exec.return_value.wait.return_value = 0
    adapter = SandboxAdapter()
    with patch.object(adapter, "_lookup", return_value=(sb, "team")):
        adapter.apply_config("sb-1", "team", {"environmentCredential": "ENVIRONMENT_SECRET"})
    assert "ENVIRONMENT_SECRET" not in str(sb.exec.call_args)
    assert json.loads(sb.exec.return_value.stdin.write.call_args.args[0]) == {
        "environmentCredential": "ENVIRONMENT_SECRET"}


def test_outage_is_not_treated_as_confirmed_termination():
    adapter = SandboxAdapter()
    with patch.object(adapter, "_lookup", side_effect=SandboxAccessError("network unavailable")), \
         pytest.raises(SandboxAccessError):
        adapter.is_running("sb-1", "team")
    with patch.object(adapter, "_lookup", side_effect=modal.exception.NotFoundError("gone")):
        assert adapter.is_running("sb-1", "team") is False


def test_unknown_profile_never_falls_back_to_default_credentials():
    with patch("sandbox.t3_connect._sandbox.load_profiles_config", return_value={"known": {}}), \
         patch("sandbox.t3_connect._sandbox.get_client_for_profile") as get_client, \
         pytest.raises(SandboxAccessError):
        SandboxAdapter().describe("sb-1", "typo")
    get_client.assert_not_called()
