"""Reaching the Factory Host ledger: the in-container operator, the SSH transport, and how a command reports refusal (ADR 0188)."""

import io
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from sandbox._infra_helpers import VpsSshConfig
from sandbox.factory_reservations import (
    LEDGER_FILE,
    ReservationConflict,
    ReservationLedger,
    ReservationRefused,
    ReservationUnavailable,
)
from sandbox.factory_reservations import _remote
from sandbox.factory_reservations._operator import main as operator_main
from sandbox.host_key import HostKeyError

pytestmark = pytest.mark.slow_sandbox

# Captured before the autouse fixture swaps in a local ledger, so these tests exercise the real resolver.
ORIGINAL_RESOLVE_TRANSPORT = _remote.resolve_transport
CONFIG = VpsSshConfig(host="factory-host.test", key_path=Path("/nonexistent/key"))


def _runner(stdout: str | bytes, *, returncode: int = 0, stderr: bytes = b""):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        out = stdout.encode("utf-8") if isinstance(stdout, str) else stdout
        return subprocess.CompletedProcess(command, returncode, out, stderr)

    return run, calls


def _answer(payload: dict) -> str:
    return json.dumps(payload) + "\n"


def _operate(ledger, request: dict) -> dict:
    stdout = io.StringIO()
    operator_main(stdin=io.StringIO(json.dumps(request)), stdout=stdout, ledger=ledger)
    return json.loads(stdout.getvalue())


def test_the_operator_acquires_and_reports_the_token_as_one_json_line(tmp_path):
    stdin = io.StringIO(json.dumps({"op": "acquire", "scope": "live", "owner": "a", "purpose": "p", "ttl_seconds": 600}))
    stdout = io.StringIO()

    status = operator_main(stdin=stdin, stdout=stdout, ledger=ReservationLedger(tmp_path / LEDGER_FILE))

    payload = json.loads(stdout.getvalue())
    assert status == 0
    assert payload["ok"] is True
    assert payload["result"]["state"] == "active"
    assert payload["result"]["token"]


def test_the_operator_reports_a_conflict_with_its_holders_as_data(tmp_path):
    ledger = ReservationLedger(tmp_path / LEDGER_FILE)
    ledger.acquire(scope="host", owner="maintainer", purpose="upgrade", ttl_seconds=600)

    payload = _operate(ledger, {"op": "acquire", "scope": "live", "owner": "a", "purpose": "p", "ttl_seconds": 600})

    assert payload["code"] == "conflict"
    assert payload["holders"][0]["owner"] == "maintainer"


@pytest.mark.parametrize(
    "request_body",
    [
        {"op": "__init__"},
        {"op": "status", "bogus": 1},
        {"op": "release"},
        ["not", "an", "object"],
    ],
)
def test_the_operator_refuses_unknown_operations_and_malformed_requests(tmp_path, request_body):
    stdin = io.StringIO(json.dumps(request_body))
    stdout = io.StringIO()

    operator_main(stdin=stdin, stdout=stdout, ledger=ReservationLedger(tmp_path / LEDGER_FILE))

    payload = json.loads(stdout.getvalue())
    assert payload["ok"] is False
    assert payload["code"] == "invalid"


def test_the_operator_refuses_input_that_is_not_json(tmp_path):
    stdout = io.StringIO()

    operator_main(stdin=io.StringIO("not json"), stdout=stdout, ledger=ReservationLedger(tmp_path / LEDGER_FILE))

    assert json.loads(stdout.getvalue())["code"] == "invalid"


def test_the_remote_ledger_sends_the_token_on_stdin_and_never_on_the_command_line():
    run, calls = _runner(_answer({"ok": True, "result": {"state": "active"}}))

    _remote.RemoteLedger(CONFIG, runner=run).renew(reservation_id="r1", token="secret-token-value", ttl_seconds=600)

    command, kwargs = calls[0]
    assert b"secret-token-value" in kwargs["input"]
    assert not any("secret-token-value" in part for part in command)
    assert any("python3 -c" in part for part in command)
    assert "factory_reservations_host" in " ".join(command)
    payload = json.loads(kwargs["input"])
    assert payload["request"]["token"] == "secret-token-value"
    assert payload["ledger_path"].endswith("/opt/factory-reservations/factory-reservations.sqlite3")


def test_status_noise_before_the_json_answer_is_ignored():
    run, _ = _runner("Pulling worker image...\nprogress 50%\n" + _answer({"ok": True, "result": {"reservations": []}}))

    assert _remote.RemoteLedger(CONFIG, runner=run).status() == {"reservations": []}


@pytest.mark.parametrize(
    ("code", "error_class"),
    [("conflict", ReservationConflict), ("refused", ReservationRefused), ("invalid", Exception)],
)
def test_a_refusal_from_the_factory_host_is_raised_with_its_holders(code, error_class):
    holder = {"id": "r1", "owner": "agent-a"}
    run, _ = _runner(_answer({"ok": False, "code": code, "error": "blocked", "holders": [holder]}))

    with pytest.raises(error_class, match="blocked") as raised:
        _remote.RemoteLedger(CONFIG, runner=run).check(scope="live")

    if isinstance(raised.value, (ReservationConflict, ReservationRefused)):
        assert raised.value.holders == [holder]


def test_an_answer_that_never_arrives_is_unavailable_and_says_why():
    run, _ = _runner("", returncode=255, stderr=b"Cannot connect to the Docker daemon")

    with pytest.raises(ReservationUnavailable, match="Docker daemon"):
        _remote.RemoteLedger(CONFIG, runner=run).status()


def test_a_timed_out_answer_is_unavailable_not_a_free_scope():
    def hang(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    with pytest.raises(ReservationUnavailable, match="did not answer"):
        _remote.RemoteLedger(CONFIG, runner=hang).check(scope="live")


def test_a_host_key_problem_is_unavailable_rather_than_an_unguarded_deploy(monkeypatch):
    def refuse(*args, **kwargs):
        raise HostKeyError("Factory Host key is not pinned")

    monkeypatch.setattr(_remote, "build_ssh_cmd", refuse)

    with pytest.raises(ReservationUnavailable, match="not pinned"):
        _remote.RemoteLedger(CONFIG, runner=lambda *a, **k: None).status()


def test_a_factory_host_with_a_local_state_directory_uses_the_ledger_file_directly(tmp_path, monkeypatch):
    monkeypatch.setenv(_remote.HOST_STATE_ENV, str(tmp_path))

    transport = ORIGINAL_RESOLVE_TRANSPORT()

    assert isinstance(transport, ReservationLedger)
    assert transport.path == tmp_path / LEDGER_FILE


def test_an_operator_machine_reaches_the_ledger_over_ssh(monkeypatch, tmp_path):
    monkeypatch.setenv(_remote.HOST_STATE_ENV, str(tmp_path / "absent"))

    transport = ORIGINAL_RESOLVE_TRANSPORT(CONFIG)

    assert isinstance(transport, _remote.RemoteLedger)


def test_a_host_config_failure_is_unavailable(monkeypatch):
    def missing(**_kwargs):
        raise FileNotFoundError("no saved Factory Host connection")

    monkeypatch.setattr("sandbox.infra_deploy.resolve_vps_ssh_config", missing)

    with pytest.raises(ReservationUnavailable, match="no saved Factory Host connection"):
        _remote.host_config(dotenv={})


def test_run_reserved_runs_the_command_under_a_free_scope_and_returns_its_result(factory_reservation_ledger):
    result = _remote.run_reserved("live", "Live Factory deploy", lambda: 0, config=None)

    assert result == 0
    assert factory_reservation_ledger.status() == []


def test_run_reserved_refuses_and_reports_exit_status_three_when_another_holder_owns_the_scope(
    factory_reservation_ledger, capsys
):
    factory_reservation_ledger.acquire(scope="live", owner="agent-a", purpose="verify", ttl_seconds=600)
    ran = []

    status = _remote.run_reserved("live", "Live Factory deploy", lambda: ran.append(True) or 0)

    assert status == 3
    assert ran == []
    assert "agent-a" in capsys.readouterr().err


def test_run_reserved_returns_one_when_the_ledger_cannot_be_reached(monkeypatch, capsys):
    def unreachable(config=None):
        raise ReservationUnavailable("The Factory Host reservation ledger did not answer.")

    monkeypatch.setattr(_remote, "resolve_transport", unreachable)

    assert _remote.run_reserved("staging", "Staging Factory deploy", lambda: 0) == 1
    assert "did not answer" in capsys.readouterr().err


def test_run_reserved_without_a_scope_needs_no_ledger(monkeypatch):
    monkeypatch.setattr(_remote, "resolve_transport", lambda config=None: pytest.fail("no ledger for docs work"))

    assert _remote.run_reserved(None, "Docs publish", lambda: 7) == 7


def test_a_session_reservation_for_the_wrong_scope_stops_the_command(factory_reservation_ledger, monkeypatch, capsys):
    session = factory_reservation_ledger.acquire(scope="staging", owner="agent-a", purpose="verify", ttl_seconds=600)
    monkeypatch.setenv("FACTORY_RESERVATION_ID", session["id"])
    monkeypatch.setenv("FACTORY_RESERVATION_TOKEN", session["token"])

    status = _remote.run_reserved("live", "Live Factory deploy", lambda: 0)

    assert status == 3
    assert "Staging Factory" in capsys.readouterr().err


def test_report_refusal_distinguishes_a_blocked_scope_from_a_broken_ledger(capsys):
    assert _remote.report_refusal(ReservationConflict("busy")) == 3
    assert _remote.report_refusal(ReservationUnavailable("down")) == 1
    assert "busy" in capsys.readouterr().err



def test_the_sent_host_sources_run_without_the_sandbox_package(tmp_path):
    """The SSH transport sends stdlib-only source that a bare host Python 3.10+ executes on a clean host."""
    scopes_source, ledger_source = _remote._ledger_sources()
    ledger_path = tmp_path / "factory-reservations" / LEDGER_FILE
    request = {
        "scopes": scopes_source,
        "ledger": ledger_source,
        "ledger_path": str(ledger_path),
        "request": {
            "op": "acquire", "scope": "host", "owner": "agent-a", "purpose": "first guarded command",
            "ttl_seconds": 600,
        },
    }
    completed = subprocess.run(
        [sys.executable, "-I", "-S", "-c", _remote._remote_script()],
        input=json.dumps(request), capture_output=True, text=True, cwd=tmp_path,
        env={"PATH": os.environ.get("PATH", "")}, timeout=30, check=False,
    )
    assert completed.returncode == 0, completed.stderr
    answer = json.loads(completed.stdout)
    assert answer["ok"] is True
    assert answer["result"]["state"] == "active"
    assert ledger_path.is_file()
    assert ledger_path.parent.stat().st_mode & 0o777 == 0o700
    assert ledger_path.stat().st_mode & 0o777 == 0o600


def test_the_host_command_reports_missing_python3_with_install_guidance(tmp_path):
    empty_bin = tmp_path / "bin"
    empty_bin.mkdir()
    completed = subprocess.run(
        ["/bin/sh", "-c", _remote._remote_command()], input="{}", capture_output=True, text=True,
        env={"PATH": str(empty_bin)}, timeout=30, check=False,
    )
    assert completed.returncode == 127
    assert _remote.HOST_PYTHON_HELP in completed.stderr


def test_a_host_exit_127_is_reported_with_the_python_requirement():
    run, _ = _runner("", returncode=127, stderr=b"python3 not found")
    with pytest.raises(ReservationUnavailable, match="Python 3.10 or newer"):
        _remote.RemoteLedger(CONFIG, runner=run).status()
