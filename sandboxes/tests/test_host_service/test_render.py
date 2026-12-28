"""Host-service address, environment, unit-template, and runtime-helper tests (ADR 0248)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from sandbox import backend_addresses as addresses
from sandbox._dashboard_env import build_staging_remote_env
from sandbox.host_api import render_host_api_route, render_preview_api_route
from sandbox.host_service import HostServiceLayout, installed_module_command, render_unit
from sandbox.host_service import _runtime
from sandbox.host_service._env import build_host_service_env, render_env_text

pytestmark = pytest.mark.slow_sandbox

COMMIT = "a" * 40
ENV_VARS = (
    addresses.HOST_SERVICE_BIND_ADDRESS_VAR,
    *addresses.HOST_SERVICE_PORT_VARS.values(),
    "FACTORY_HOST_SERVICE_ROOT",
    "SANDBOX_DASHBOARD_UPSTREAM",
    "FACTORY_STAGING_BACKEND_UPSTREAM",
)


@pytest.fixture(autouse=True)
def clean_host_service_env(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def test_host_service_defaults_keep_container_address_defaults():
    assert addresses.host_service_bind_address() == "172.24.0.1"
    assert addresses.host_service_ports() == {"live": 8780, "staging": 8781}
    assert addresses.host_service_bind("live") == "172.24.0.1:8780"
    assert addresses.host_service_bind("staging") == "172.24.0.1:8781"
    assert addresses.host_service_origin("live") == "http://172.24.0.1:8780"
    assert addresses.factory_backend_upstream() == "factory-backend:8000"
    assert addresses.staging_backend_upstream() == "factory-staging-backend:8000"


def test_host_service_addresses_and_ports_are_configurable():
    values = {
        addresses.HOST_SERVICE_BIND_ADDRESS_VAR: "172.25.0.1",
        addresses.HOST_SERVICE_PORT_VARS["live"]: "8790",
        addresses.HOST_SERVICE_PORT_VARS["staging"]: "8791",
    }
    assert addresses.host_service_bind("live", values) == "172.25.0.1:8790"
    assert addresses.host_service_bind("staging", values) == "172.25.0.1:8791"


@pytest.mark.parametrize(
    "value",
    ["0.0.0.0", "::", "127.0.0.1", "127.1.2.3", "::1", "localhost", "not-an-ip"],
)
def test_host_service_bind_refuses_loopback_every_interface_and_non_ip(value):
    with pytest.raises(ValueError, match="FACTORY_HOST_SERVICE_BIND_ADDRESS"):
        addresses.host_service_bind_address({addresses.HOST_SERVICE_BIND_ADDRESS_VAR: value})


def test_blank_host_service_bind_falls_back_to_the_bridge_default():
    assert addresses.host_service_bind_address({addresses.HOST_SERVICE_BIND_ADDRESS_VAR: "   "}) == "172.24.0.1"


@pytest.mark.parametrize("value", ["0", "65536", "abc", "-1"])
def test_host_service_port_must_be_valid(value):
    with pytest.raises(ValueError, match="FACTORY_HOST_SERVICE_LIVE_PORT"):
        addresses.host_service_port("live", {addresses.HOST_SERVICE_PORT_VARS["live"]: value})


def test_live_and_preview_ports_must_differ():
    values = {
        addresses.HOST_SERVICE_PORT_VARS["live"]: "8790",
        addresses.HOST_SERVICE_PORT_VARS["staging"]: "8790",
    }
    with pytest.raises(ValueError, match="must be different ports"):
        addresses.host_service_ports(values)


def test_host_service_role_must_be_live_or_staging():
    with pytest.raises(ValueError, match="role must be one of"):
        addresses.host_service_role("production")


def test_configured_host_service_bind_routes_caddy_and_preview_env_through_existing_seams(monkeypatch):
    monkeypatch.setenv("SANDBOX_DASHBOARD_UPSTREAM", addresses.host_service_bind("live"))
    route = render_host_api_route("https://api.apps.example.com")
    assert "reverse_proxy 172.24.0.1:8780 {" in route

    monkeypatch.setenv("FACTORY_STAGING_BACKEND_UPSTREAM", addresses.host_service_bind("staging"))
    env = build_staging_remote_env(
        Path("/tmp"),
        {"APPS_BASE_DOMAIN": "apps.example.com", "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj"},
        base_domain="apps.example.com",
        username="u",
        password="p",
        dashboard_commit=COMMIT,
    )
    assert env["SANDBOX_CONTROL_PLANE_URL"] == "http://172.24.0.1:8781"
    assert "reverse_proxy 172.24.0.1:8781 {" in render_preview_api_route("apps.example.com")


def test_unit_renders_live_and_preview_with_distinct_bridge_ports_and_hardening():
    layout = HostServiceLayout()
    for role, port in (("live", 8780), ("staging", 8781)):
        unit = render_unit(role, layout=layout)
        assert f"EnvironmentFile=/opt/factory-backend/{role}/current/.env" in unit
        assert (
            f'Environment="PATH=/opt/factory-backend/{role}/current/tools/bin:'
            f'/opt/factory-backend/{role}/current/tools/node/bin:'
            '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"'
        ) in unit
        assert (
            f"ExecStart=/opt/factory-backend/{role}/current/.venv/bin/uvicorn sandbox.server:app "
            f"--host 172.24.0.1 --port {port} --workers 1"
        ) in unit
        assert "WorkingDirectory=/opt/factory-backend/" + role + "/current" in unit
        assert "After=network-online.target docker.service" in unit
        assert "Restart=on-failure" in unit
        assert "UMask=0077" in unit
        assert "NoNewPrivileges=true" in unit
        assert "ProtectSystem=full" in unit
        assert "docker.sock" not in unit
        assert "{{" not in unit
    assert "--port 8780" in render_unit("live", layout=layout)
    assert "--port 8781" in render_unit("staging", layout=layout)


def test_unit_render_refuses_loopback_and_uses_custom_service_root():
    with pytest.raises(ValueError, match="FACTORY_HOST_SERVICE_BIND_ADDRESS"):
        render_unit("live", layout=HostServiceLayout(), bind_address="127.0.0.1")
    unit = render_unit(
        "live", layout=HostServiceLayout(root="/srv/factory-backend"), bind_address="172.25.0.1", port=8790,
    )
    assert "WorkingDirectory=/srv/factory-backend/live/current" in unit
    assert "--host 172.25.0.1 --port 8790 --workers 1" in unit
    assert (
        'Environment="PATH=/srv/factory-backend/live/current/tools/bin:'
        '/srv/factory-backend/live/current/tools/node/bin:'
        '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"'
    ) in unit


def _base_env() -> dict[str, str]:
    return {"APPS_BASE_DOMAIN": "apps.example.com", "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard"}


def test_host_service_env_renders_explicit_runtime_and_no_container_keys(tmp_path):
    live = build_host_service_env(
        tmp_path, _base_env(), role="live", version="v1.2.3", commit=COMMIT,
        base_domain="apps.example.com", username="operator", password="secret",
    )
    staging = build_host_service_env(
        tmp_path, _base_env(), role="staging", version="v1.2.3", commit=COMMIT,
        base_domain="apps.example.com", username="operator", password="secret",
    )
    for env, role, port in ((live, "live", "8780"), (staging, "staging", "8781")):
        assert env["FACTORY_INSTANCE_ROLE"] == role
        assert env["FACTORY_BACKEND_HOST"] == "172.24.0.1"
        assert env["FACTORY_BACKEND_PORT"] == port
        assert env["FACTORY_BACKEND_LOCAL"] == "1"
        assert env["FACTORY_MAINTENANCE_TRACKING"] == "1"
        assert env["FACTORY_STATE_DB_PATH"].endswith("/factory.db")
        assert env["FACTORY_STATE_DB_PATH"].startswith(env["FACTORY_DATA_DIR"] + "/")
        assert env["SANDBOX_CONTROL_PLANE_URL"] == f"http://172.24.0.1:{port}"
        assert env["T3_HOST_BASE_DIR"]
        assert env["T3_HOST_PUBLIC_URL"] == ("https://t3.apps.example.com" if role == "live" else "")
        assert env["FACTORY_PUBLIC_URL"] == (
            "https://apps.example.com" if role == "live" else "https://sf-factory-preview.vercel.app"
        )
        assert env["SOFTWARE_FACTORY_COMMIT"] == COMMIT
        assert env["SOFTWARE_FACTORY_COMMIT_SHORT"] == COMMIT[:7]
        assert env["FACTORY_HOST_SERVICE"] == "1"
        assert env["FACTORY_HOST_SERVICE_TOOLS_DIR"] == (
            f"/opt/factory-backend/{role}/releases/v1.2.3-{COMMIT[:12]}/tools"
        )
        assert env["AGY_CLI_DISABLE_AUTO_UPDATE"] == "1"
        assert env["OPENCODE_DISABLE_AUTOUPDATE"] == "1"
        for key in env:
            assert "CONTAINER_NAME" not in key and "COMPOSE" not in key and not key.endswith("_IMAGE")
    assert live["FACTORY_DATA_DIR"] != staging["FACTORY_DATA_DIR"]
    assert live["FACTORY_DATA_DIR"] == "/opt/sandbox-dashboard/.data"
    assert staging["FACTORY_DATA_DIR"] == "/opt/factory-preview/.data"
    text = render_env_text(
        tmp_path, _base_env(), role="live", version="v1.2.3", commit=COMMIT,
        base_domain="apps.example.com", username="operator", password="secret",
    )
    assert "FACTORY_INSTANCE_ROLE=live" in text
    assert "FACTORY_BACKEND_LOCAL=1" in text


def test_host_service_env_honors_address_overrides_and_refuses_preview_without_project(tmp_path):
    values = {
        **_base_env(),
        addresses.HOST_SERVICE_BIND_ADDRESS_VAR: "172.25.0.1",
        addresses.HOST_SERVICE_PORT_VARS["live"]: "8790",
        addresses.HOST_SERVICE_PORT_VARS["staging"]: "8791",
    }
    live = build_host_service_env(
        tmp_path, values, role="live", version="v1.2.3", commit=COMMIT,
        base_domain="apps.example.com", username="operator", password="secret",
    )
    assert live["FACTORY_BACKEND_HOST"] == "172.25.0.1"
    assert live["FACTORY_BACKEND_PORT"] == "8790"
    with pytest.raises(ValueError, match="FACTORY_DASHBOARD_VERCEL_PROJECT_ID"):
        build_host_service_env(
            tmp_path, {"APPS_BASE_DOMAIN": "apps.example.com"}, role="staging", version="v1.2.3",
            commit=COMMIT, base_domain="apps.example.com", username="operator", password="secret",
        )


def test_installed_module_command_uses_release_runtime_and_keeps_args_quoted():
    command = installed_module_command(
        "sandbox.agent_sessions._cli", ["end", "work flow;$(x)", "--local"], role="live",
    )
    assert "docker compose" not in command and "docker exec" not in command
    assert "/opt/factory-backend/live/current/.venv/bin/python" in command
    assert "tools_bin=/opt/factory-backend/live/current/tools/bin" in command
    assert "node_bin=/opt/factory-backend/live/current/tools/node/bin" in command
    assert (
        'export PATH="$tools_bin:$node_bin:${PATH:-/usr/local/sbin:/usr/local/bin:'
        '/usr/sbin:/usr/bin:/sbin:/bin}"'
    ) in command
    assert "--env-file /opt/factory-backend/live/current/.env" in command
    assert "--module sandbox.agent_sessions._cli" in command
    assert "end 'work flow;$(x)' --local" in command
    assert "set -euo pipefail" in command


def test_runtime_helper_loads_env_file_into_environment_and_runs_module(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("FACTORY_STATE_DB_PATH=/tmp/state/factory.db\nWEB_UI_PASSWORD='secret-password'\n")
    seen = {}

    def fake_run_module(module, *, run_name, alter_sys):
        seen["module"] = module
        seen["run_name"] = run_name
        seen["alter_sys"] = alter_sys
        seen["argv"] = __import__("sys").argv
        seen["env"] = {
            "FACTORY_STATE_DB_PATH": os.environ.get("FACTORY_STATE_DB_PATH"),
            "WEB_UI_PASSWORD": os.environ.get("WEB_UI_PASSWORD"),
        }

    monkeypatch.setattr(_runtime.runpy, "run_module", fake_run_module)
    original = {name: os.environ.get(name) for name in ("FACTORY_STATE_DB_PATH", "WEB_UI_PASSWORD")}
    try:
        assert _runtime.main([
            "--env-file", str(env_file), "--module", "sandbox.agent_sessions._cli", "--", "end", "wf-1", "--local",
        ]) == 0
    finally:
        for name, value in original.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    assert seen == {
        "module": "sandbox.agent_sessions._cli",
        "run_name": "__main__",
        "alter_sys": True,
        "argv": ["sandbox.agent_sessions._cli", "end", "wf-1", "--local"],
        "env": {"FACTORY_STATE_DB_PATH": "/tmp/state/factory.db", "WEB_UI_PASSWORD": "secret-password"},
    }


def test_local_build_source_sync_includes_host_service_lock(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from sandbox import _dashboard_env

    for name in ("pyproject.toml", "requirements-host.lock", "GLOSSARY.md"):
        (tmp_path / name).write_text("x\n", encoding="utf-8")
    for name in ("sandboxes", "scripts", "app-template"):
        (tmp_path / name).mkdir()
    captured = {}

    def fake_stream(tar_cmd, ssh_cmd, *, timeout):
        captured["tar"] = list(tar_cmd)
        captured["ssh"] = list(ssh_cmd)
        captured["timeout"] = timeout

    monkeypatch.setattr(_dashboard_env, "stream_source_archive", fake_stream)
    monkeypatch.setattr(_dashboard_env, "build_ssh_cmd", lambda config, script: ["ssh", script])
    assert _dashboard_env.sync_backend_sources_to_vps(
        SimpleNamespace(remote_dir="/opt/sandbox-dashboard"), tmp_path
    )
    assert captured["tar"][-6:] == [
        "pyproject.toml", "requirements-host.lock", "GLOSSARY.md", "sandboxes", "scripts", "app-template",
    ]
    assert captured["timeout"] == 240
    assert ".backend-src" in captured["ssh"][-1]

    (tmp_path / "requirements-host.lock").unlink()
    captured.clear()
    assert not _dashboard_env.sync_backend_sources_to_vps(
        SimpleNamespace(remote_dir="/opt/sandbox-dashboard"), tmp_path
    )
    assert captured == {}
