"""Strict-SSH host-service transport tests with fake command runners (ADR 0248)."""

from __future__ import annotations

import io
import json
from pathlib import Path
import tarfile
from types import SimpleNamespace

import pytest

from sandbox.host_service._transport import HostServiceError, SshHost, _verification_script

pytestmark = pytest.mark.slow_sandbox

CONFIG = SimpleNamespace(host="factory.example.com", user="root", port=22, key_path="/tmp/key")


class Runner:
    def __init__(self, responses=None):
        self.calls: list[tuple[list[str], dict]] = []
        self.responses = list(responses or [])

    def __call__(self, command, **kwargs):
        self.calls.append((list(command), kwargs))
        response = self.responses.pop(0) if self.responses else (0, "", "")
        if isinstance(response, Exception):
            raise response
        code, stdout, stderr = response
        return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)


def _host(runner, **kwargs):
    seen = []
    def builder(config, script):
        seen.append((config, script))
        return ["ssh", config.host, script]
    host = SshHost(CONFIG, runner=runner, ssh_builder=builder, **kwargs)
    host.ssh_calls = seen
    return host


def test_commands_use_strict_ssh_builder_and_capture_output():
    runner = Runner()
    host = _host(runner)
    host.daemon_reload()
    command, kwargs = runner.calls[0]
    assert command == ["ssh", "factory.example.com", "systemctl daemon-reload"]
    assert kwargs == {"input": None, "capture_output": True, "timeout": 300, "check": False}
    assert host.ssh_calls[0][0] is CONFIG


def test_default_builder_uses_strict_infra_ssh(monkeypatch):
    seen = {}

    def fake_build(config, script):
        seen.update(config=config, script=script)
        return ["ssh", "strict"]

    import sandbox.infra_deploy

    monkeypatch.setattr(sandbox.infra_deploy, "build_ssh_cmd", fake_build)
    runner = Runner()
    SshHost(CONFIG, runner=runner).daemon_reload()
    assert runner.calls[0][0] == ["ssh", "strict"]
    assert seen == {"config": CONFIG, "script": "systemctl daemon-reload"}


def test_write_file_sends_content_on_stdin_not_command_line():
    runner = Runner()
    host = _host(runner)
    host.write_file("/opt/factory-backend/live/current/.env", "WEB_UI_PASSWORD=super-secret\n", mode="0600")
    command, kwargs = runner.calls[0]
    script = command[-1]
    assert "super-secret" not in script
    assert kwargs["input"] == b"WEB_UI_PASSWORD=super-secret\n"
    assert "chmod 0600" in script
    assert "mktemp" in script and "mv -f" in script
    assert "/opt/factory-backend/live/current/.env" in script


def test_write_file_refuses_relative_path_and_bad_mode():
    host = _host(Runner())
    with pytest.raises(HostServiceError, match="absolute path"):
        host.write_file("relative/.env", "x")
    with pytest.raises(HostServiceError, match="Invalid host-service file mode"):
        host.write_file("/opt/x", "x", mode="600; rm -rf /")


def test_read_file_returns_none_on_missing_and_content_when_present():
    runner = Runner([(3, "", ""), (0, "hello\n", "")])
    host = _host(runner)
    assert host.read_file("/opt/missing") is None
    assert host.read_file("/opt/present") == "hello\n"
    assert "exit 3" in runner.calls[0][0][-1]


def test_read_file_raises_on_other_failures():
    host = _host(Runner([(1, "", "denied")]))
    with pytest.raises(HostServiceError, match="denied"):
        host.read_file("/opt/secret")


def test_upload_directory_streams_a_safe_tar_and_refuses_an_existing_release(tmp_path):
    source = tmp_path / "release"
    (source / "sandboxes").mkdir(parents=True)
    (source / "sandboxes" / "server.py").write_text("print('ok')\n")
    (source / "requirements-host.lock").write_text("x==1 --hash=sha256:" + "a" * 64 + "\n")
    runner = Runner()
    host = _host(runner)
    host.upload_directory(source, "/opt/factory-backend/live/releases/r1")
    command, kwargs = runner.calls[0]
    script = command[-1]
    assert "already exists" in script
    assert "tar -xzf - -C" in script
    assert "chmod 0700" in script
    with tarfile.open(fileobj=io.BytesIO(kwargs["input"]), mode="r:gz") as archive:
        names = set(archive.getnames())
    assert {"sandboxes", "sandboxes/server.py", "requirements-host.lock"} <= names


def test_upload_directory_rejects_symlink_sources(tmp_path):
    source = tmp_path / "release"
    source.mkdir()
    (source / "real").write_text("x")
    (source / "link").symlink_to("real")
    with pytest.raises(HostServiceError, match="link or special file"):
        _host(Runner()).upload_directory(source, "/opt/release")


def test_release_activation_and_systemd_commands():
    runner = Runner()
    host = _host(runner)
    host.activate_release("/opt/factory-backend/live", "v1.0.0-aaaaaaaaaaaa")
    activation = runner.calls[0][0][-1]
    assert "ln -s -- \"releases/v1.0.0-aaaaaaaaaaaa\"" in activation
    assert "mv -Tf" in activation
    host.enable_service("factory-backend-live.service")
    host.restart_service("factory-backend-live.service")
    host.stop_service("factory-backend-live.service")
    assert "systemctl enable -- factory-backend-live.service" in runner.calls[1][0][-1]
    assert "systemctl restart -- factory-backend-live.service" in runner.calls[2][0][-1]
    assert "systemctl disable --now" in runner.calls[3][0][-1]
    with pytest.raises(HostServiceError, match="unit name"):
        host.enable_service("bad; rm -rf /")


def test_stop_service_propagates_failure_when_unit_remains_active():
    runner = Runner([(1, "", "stop denied"), (0, "", "")])
    host = _host(runner)
    with pytest.raises(HostServiceError, match="stop denied"):
        host.stop_service("factory-backend-live.service")
    assert runner.calls[0][0][-1] == "systemctl disable --now -- factory-backend-live.service"
    assert runner.calls[1][0][-1] == "systemctl is-active --quiet -- factory-backend-live.service"


@pytest.mark.parametrize("inactive_code", [1, 3, 4])
def test_stop_service_tolerates_absent_or_inactive_unit(inactive_code):
    runner = Runner([(1, "", "Unit not loaded"), (inactive_code, "", "")])
    _host(runner).stop_service("factory-backend-live.service")
    assert len(runner.calls) == 2
    assert runner.calls[1][0][-1] == "systemctl is-active --quiet -- factory-backend-live.service"


def test_remove_tree_refuses_root_and_quotes_paths():
    runner = Runner()
    host = _host(runner)
    host.remove_tree("/opt/factory-backend/live/releases/a b")
    assert runner.calls[0][0][-1] == "rm -rf -- '/opt/factory-backend/live/releases/a b'"
    with pytest.raises(HostServiceError, match="filesystem root"):
        host.remove_tree("/")


def test_install_environment_uses_venv_and_hash_verified_lock_only():
    runner = Runner()
    host = _host(runner)
    host.install_environment("/opt/factory-backend/live/releases/r1")
    script = runner.calls[0][0][-1]
    assert "python3 -m venv .venv" in script
    assert ".venv/bin/python -m pip install" in script
    assert "--require-hashes -r requirements-host.lock" in script
    assert "pyproject.toml" not in script
    assert "requirements.txt" not in script
    assert "modal>=1" not in script and "fastapi>=" not in script
    assert "sys.version_info >= (3, 11)" in script
    assert script.index("--require-hashes -r requirements-host.lock") < script.index(
        'curl -fsSL https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.gz'
    )


def test_install_environment_installs_pinned_host_clis_verified_without_runtime_installers():
    runner = Runner()
    host = _host(runner)
    host.install_environment("/opt/factory-backend/live/releases/r1")
    script = runner.calls[0][0][-1]

    assert 'release=/opt/factory-backend/live/releases/r1' in script
    assert 'curl -fsSL https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.gz' in script
    assert "sha256sum -c -" in script and "sha512sum -c -" in script
    assert '"$stage/node/bin/npm" install --global --prefix "$stage/node"' in script
    assert 'mv -T -- "$stage" "$tools"' in script
    assert "deb.nodesource.com" not in script
    assert "npx --yes" not in script
    assert "opencode.ai/v2/install" not in script
    assert runner.calls[0][1]["timeout"] == 1800


def test_verify_backend_requests_health_and_authenticated_version_without_secret_arguments():
    payload = {
        "ok": True,
        "health": {"status": "ok", "app": "factory-backend"},
        "version": {"commit": "a" * 40, "commit_short": "aaaaaaa"},
    }
    runner = Runner([(0, json.dumps(payload) + "\n", "")])
    host = _host(runner)
    result = host.verify_backend("172.24.0.1:8780", "/opt/factory-backend/live/current/.env")
    assert result == {"health": payload["health"], "version": payload["version"]}
    script = runner.calls[0][0][-1]
    assert "http://{bind}/health" in script or "http://\" + bind" in script
    assert _verification_script("172.24.0.1:8780", "/opt/factory-backend/live/current/.env") == script
    assert "WEB_UI_USERNAME" in script and "WEB_UI_PASSWORD" in script
    assert "secret" not in script
    assert "Authorization" in script and "/api/version" in script
    assert runner.calls[0][1]["timeout"] == 15


def test_verify_backend_reports_failure_and_malformed_answers():
    failed = SimpleNamespace(returncode=0, stdout=json.dumps({"ok": False, "error": "URLError: refused"}), stderr="")
    host = _host(Runner([(0, failed.stdout, "")]))
    with pytest.raises(HostServiceError, match="refused"):
        host.verify_backend("172.24.0.1:8780", "/opt/x/.env")
    missing = _host(Runner([(0, "not json\n", "")]))
    with pytest.raises(HostServiceError, match="no JSON answer"):
        missing.verify_backend("172.24.0.1:8780", "/opt/x/.env")


def test_command_failures_and_timeouts_are_fixed_text_errors(tmp_path):
    host = _host(Runner([(1, "", "denied"), TimeoutError("slow")]))
    with pytest.raises(HostServiceError, match="denied"):
        host.daemon_reload()
    with pytest.raises(HostServiceError, match="did not answer"):
        host.daemon_reload()


def test_verification_script_compiles():
    script = _verification_script("172.24.0.1:8780", "/opt/x/.env")
    body = script.split("<<'HOST_SERVICE_VERIFY'\n", 1)[1].rsplit("HOST_SERVICE_VERIFY", 1)[0]
    compile(body, "host-service-verify", "exec")


def test_container_lifecycle_service_and_directory_probes_use_strict_ssh():
    runner = Runner([
        (0, "true\n", ""), (0, "", ""), (0, "false\n", ""),
        (0, "", ""), (0, "true\n", ""), (0, "", ""),
        (0, "", ""), (0, "", ""), (0, "", ""), (0, "", ""),
    ])
    host = _host(runner)
    assert host.container_running("factory-backend") is True
    host.stop_container("factory-backend")
    host.start_container("factory-backend")
    assert host.container_exists("factory-backend") is True
    assert host.service_active("factory-backend-live.service") is True
    assert host.directory_exists("/opt/sandbox-dashboard/.data") is True
    host.remove_file("/opt/factory-backend/live/cutover.json")

    scripts = [call[0][-1] for call in runner.calls]
    assert "docker inspect -f '{{.State.Running}}' factory-backend" in scripts[0]
    assert scripts[1] == "docker stop -- factory-backend"
    assert scripts[3] == "docker start -- factory-backend"
    assert "docker inspect factory-backend >/dev/null 2>&1" in scripts[5]
    assert "systemctl is-active --quiet -- factory-backend-live.service" in scripts[6]
    assert "test -d /opt/sandbox-dashboard/.data" in scripts[7]
    assert scripts[8] == "rm -f -- /opt/factory-backend/live/cutover.json"
    with pytest.raises(HostServiceError, match="container name"):
        host.container_running("bad; rm -rf /")


def test_stop_container_refuses_when_container_remains_running_and_start_refuses_when_stopped():
    host = _host(Runner([(0, "", ""), (0, "true\n", "")]))
    with pytest.raises(HostServiceError, match="still running"):
        host.stop_container("factory-backend")
    host = _host(Runner([(0, "", ""), (0, "false\n", "")]))
    with pytest.raises(HostServiceError, match="not running"):
        host.start_container("factory-backend")


def test_verify_origin_requests_health_and_authenticated_version_through_route():
    payload = {
        "ok": True,
        "health": {"status": "ok", "app": "factory-backend"},
        "version": {"commit": "a" * 40},
    }
    host = _host(Runner([(0, json.dumps(payload) + "\n", "")]))
    result = host.verify_origin("https://api.apps.example.com/", "/opt/factory-backend/live/current/.env")
    assert result["version"]["commit"] == "a" * 40
    script = host.ssh_calls[0][1]
    assert 'base_url = "https://api.apps.example.com"' in script
    assert "WEB_UI_PASSWORD" in script and "secret" not in script
    with pytest.raises(HostServiceError, match="route origin"):
        host.verify_origin("https://api.apps.example.com/path", "/opt/x/.env")


def test_apply_ingress_configuration_uses_injected_runner_and_ingress_result():
    runner = Runner([(0, b"FACTORY_CHANGED\n", b"")])
    host = _host(runner)
    result = host.apply_ingress_configuration({"conf/apps/demo.caddy": "demo.example.com {}"})
    assert result.success and result.changed
    command, kwargs = runner.calls[0]
    assert command[0] == "ssh" and "bash -c" in command[-1]
    assert kwargs["input"].startswith(b"\x1f\x8b")
    assert kwargs["timeout"] == 360


def test_origin_verification_script_compiles():
    from sandbox.host_service._transport import _origin_verification_script

    script = _origin_verification_script("https://api.apps.example.com", "/opt/x/.env")
    body = script.split("<<'HOST_SERVICE_VERIFY'\n", 1)[1].rsplit("HOST_SERVICE_VERIFY", 1)[0]
    compile(body, "host-service-route-verify", "exec")
