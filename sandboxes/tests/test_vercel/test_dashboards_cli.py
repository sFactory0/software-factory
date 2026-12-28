"""CLI wiring for explicit Vercel dashboard releases and the Factory Host operation boundary."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest

from sandbox import dashboards_vercel_cli as cli
from sandbox import host_operations

pytestmark = pytest.mark.slow_sandbox

COMMIT = "a" * 40


def test_python_m_runs_main_and_its_exit_status_reaches_the_caller(tmp_path):
    result = __import__("subprocess").run(
        [__import__("sys").executable, "-m", "sandbox.dashboards_vercel_cli", "--status", "--recover"],
        cwd=tmp_path, env={"PATH": __import__("os").environ.get("PATH", ""), "PYTHONPATH": "sandboxes"},
        capture_output=True, text=True, timeout=120, check=False,
    )

    assert result.returncode == 2
    assert "--recover requires --deploy." in result.stderr


class FakeDashboards:
    env = {"FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard"}

    def __init__(self):
        self.calls = []

    def deploy(self, commit, **kwargs):
        self.calls.append(("deploy", commit, kwargs))
        return {"available": True}

    def record(self, commit, **kwargs):
        self.calls.append(("record", commit, kwargs))
        return {"available": True}

    def refresh(self):
        self.calls.append(("refresh",))
        return {"available": True}

    def status(self):
        self.calls.append(("status",))
        return {"available": True}


def test_cli_deploy_forwards_explicit_recovery_and_marker(monkeypatch, capsys):
    dashboards = FakeDashboards()
    monkeypatch.setattr(cli, "_services", lambda: dashboards)
    monkeypatch.setattr(cli, "_factory_root", lambda: __import__("pathlib").Path("/tmp"))  # noqa: S108
    monkeypatch.setattr(cli, "_input_fingerprints", lambda *_: {"dashboard": "d" * 64})
    monkeypatch.setattr(host_operations, "_local_mode", lambda *_a, **_kw: True)

    assert cli.main(["--deploy", "--commit", COMMIT, "--recover"]) == 0
    assert cli.main(["--deploy", "--commit", COMMIT]) == 0
    assert cli.main(["--record", "--commit", COMMIT]) == 0
    assert dashboards.calls == [
        ("deploy", COMMIT, {"recover": True, "input_fingerprints": {"dashboard": "d" * 64}}),
        ("deploy", COMMIT, {"recover": False, "input_fingerprints": {"dashboard": "d" * 64}}),
        ("record", COMMIT, {"input_fingerprints": {"dashboard": "d" * 64}}),
    ]
    assert '"available": true' in capsys.readouterr().out


def test_cli_status_and_refresh_need_no_commit(monkeypatch, capsys):
    dashboards = FakeDashboards()
    monkeypatch.setattr(cli, "_services", lambda: dashboards)
    monkeypatch.setattr(host_operations, "_local_mode", lambda *_a, **_kw: True)

    assert cli.main(["--status"]) == 0
    assert cli.main(["--refresh"]) == 0
    assert dashboards.calls == [("status",), ("refresh",)]
    assert '"available": true' in capsys.readouterr().out


def test_cli_recover_requires_deploy_before_loading_services(monkeypatch):
    def fail():
        raise AssertionError("services must not load for invalid arguments")

    monkeypatch.setattr(cli, "_services", fail)
    with pytest.raises(SystemExit) as error:
        cli.main(["--status", "--recover"])

    assert error.value.code == 2


@pytest.mark.parametrize("argv", [
    ["--deploy", "--commit", COMMIT, "--kind", "deployer"],
    ["--deploy", "--commit", COMMIT, "--input-fingerprint", "a" * 64],
    ["--status", "--kind", "dashboard"],
    ["--deploy", "--commit", "short"],
    ["--record"],
])
def test_cli_removed_kind_and_fingerprint_options_and_missing_commit_are_refused(monkeypatch, argv):
    def fail():
        raise AssertionError("services must not load for invalid arguments")

    monkeypatch.setattr(cli, "_services", fail)
    with pytest.raises(SystemExit) as error:
        cli.main(argv)

    assert error.value.code == 2


def test_remote_host_operation_uses_installed_host_service_module(monkeypatch):
    calls = []

    def runner(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(
            returncode=0, stderr=b"",
            stdout=json.dumps({"ok": True, "result": {"available": True}}).encode(),
        )

    monkeypatch.setattr(host_operations, "_local_mode", lambda *_a, **_kw: False)
    monkeypatch.setattr(host_operations, "_runtime_env", lambda: {})
    monkeypatch.setattr(host_operations, "_build_ssh", lambda config, script: ["ssh", "host", script])

    result = host_operations.run_host_operation(
        "dashboards", {"action": "status"}, config=SimpleNamespace(host="host"), runner=runner,
    )

    assert result == {"available": True}
    command, kwargs = calls[0]
    assert command[0] == "ssh"
    script = command[-1]
    assert "docker exec" not in script and "docker compose" not in script
    assert "/opt/factory-backend/live/current/.venv/bin/python" in script
    assert "--env-file /opt/factory-backend/live/current/.env" in script
    assert "--module sandbox.host_operations -- serve dashboards" in script
    assert json.loads(kwargs["input"]) == {"operation": "dashboards", "payload": {"action": "status"}}
    assert kwargs["timeout"] == host_operations.OPERATION_TIMEOUT_SECONDS


def test_remote_host_operation_reports_a_host_key_failure(monkeypatch):
    from sandbox.host_key import HostKeyError

    monkeypatch.setattr(host_operations, "_local_mode", lambda *_a, **_kw: False)
    monkeypatch.setattr(host_operations, "_runtime_env", lambda: {})
    monkeypatch.setattr(host_operations, "_resolve_config", lambda: (_ for _ in ()).throw(HostKeyError("not pinned")))

    with pytest.raises(RuntimeError, match="not pinned"):
        host_operations.run_host_operation("dashboards", {"action": "status"})


def test_remote_host_operation_reports_an_error_answer(monkeypatch):
    monkeypatch.setattr(host_operations, "_local_mode", lambda *_a, **_kw: False)
    monkeypatch.setattr(host_operations, "_runtime_env", lambda: {})
    monkeypatch.setattr(host_operations, "_build_ssh", lambda config, script: ["ssh"])
    runner = lambda *_a, **_kw: SimpleNamespace(  # noqa: E731
        returncode=0, stderr=b"", stdout=b'{"ok": false, "error": "provider down"}\n',
    )

    with pytest.raises(RuntimeError, match="provider down"):
        host_operations.run_host_operation(
            "dashboards", {"action": "status"}, config=SimpleNamespace(), runner=runner,
        )


def test_serve_reads_one_json_request_and_returns_one_json_line(monkeypatch):
    seen = []
    monkeypatch.setattr(
        host_operations, "_local_execute",
        lambda operation, payload: seen.append((operation, payload)) or {"ok": True},
    )
    stdout = io.StringIO()

    assert host_operations.serve(
        "docs",
        stdin=io.StringIO(json.dumps({"payload": {"commit": COMMIT}})),
        stdout=stdout,
    ) == 0
    assert json.loads(stdout.getvalue()) == {"ok": True, "result": {"ok": True}}
    assert seen == [("docs", {"commit": COMMIT})]


def test_services_read_project_id_from_current_root_env_over_stale_container_env(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_DASHBOARD_VERCEL_PROJECT_ID", "prj_stale_container")
    monkeypatch.setenv("FACTORY_STATE_DB_PATH", str(tmp_path / "factory.db"))
    (tmp_path / ".env").write_text(
        "FACTORY_DASHBOARD_VERCEL_PROJECT_ID=prj_root\nAPPS_BASE_DOMAIN=apps.example.com\n", encoding="utf-8",
    )
    monkeypatch.setattr("sandbox.config.resolve_factory_root", lambda: tmp_path)

    service = cli._services()

    assert service.env["FACTORY_DASHBOARD_VERCEL_PROJECT_ID"] == "prj_root"


def test_remote_host_operation_reads_host_service_role_and_root_from_root_dotenv(tmp_path, monkeypatch):
    import sandbox.config as config_module

    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(
            returncode=0, stderr=b"",
            stdout=json.dumps({"ok": True, "result": {"available": True}}).encode(),
        )

    for name in ("FACTORY_HOST_SERVICE_ROLE", "FACTORY_HOST_SERVICE_ROOT"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env").write_text(
        "FACTORY_HOST_SERVICE_ROLE=staging\nFACTORY_HOST_SERVICE_ROOT=/srv/factory-host\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config_module, "resolve_factory_root", lambda: tmp_path)
    monkeypatch.setattr(host_operations, "_local_mode", lambda *_a, **_kw: False)
    monkeypatch.setattr(host_operations, "_build_ssh", lambda config, script: ["ssh", "host", script])
    result = host_operations.run_host_operation(
        "dashboards", {"action": "status"}, config=SimpleNamespace(host="host"), runner=runner,
    )
    assert result == {"available": True}
    script = calls[0][-1]
    assert "/srv/factory-host/staging/current/.venv/bin/python" in script
    assert "--env-file /srv/factory-host/staging/current/.env" in script
