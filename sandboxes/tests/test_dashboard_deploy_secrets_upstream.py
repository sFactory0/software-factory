"""SECRETS_STORE_UPSTREAM from the root .env reaches the apex host API route (ADR 0241, issue #933).

The deploy parses the root .env and hands that map to the apex wiring. Most cases keep the key out of os.environ, as a
plain host shell does, so only the value parsed from the temporary .env can reach the route generator. The precedence
cases set the process value on purpose.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sandbox import dashboard_deploy, dashboard_stack_deploy
from sandbox.config import parse_env_file
from sandbox.infra_deploy import VpsSshConfig

KEY = "SECRETS_STORE_UPSTREAM"
UPSTREAM = "172.24.0.1:8790"
OTHER_UPSTREAM = "10.0.0.5:9000"
BASE_ENV = {
    "APPS_BASE_DOMAIN": "apps.example.com",
    "CLOUDFLARE_DNS_API_TOKEN": "cf-tok",
    "GH_TOKEN": "ghp_runtime",
    "WEB_UI_USERNAME": "admin",
    "WEB_UI_PASSWORD": "secret",
    "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
}


@pytest.fixture(autouse=True)
def no_process_upstream(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every case starts without the key in os.environ; a case that needs it sets it explicitly."""
    monkeypatch.delenv(KEY, raising=False)


def _apex_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, root_env_lines: list[str]) -> str:
    """Runs the dashboard deploy with a temporary root .env and returns the host API route it rendered."""
    root = tmp_path / "factory"
    source = root / "dashboard"
    source.mkdir(parents=True)
    (source / "deploy.sh").touch()
    (source / "docker-compose.stack.yml").touch()
    lines = [f"{key}={value}" for key, value in BASE_ENV.items()]
    (root / ".env").write_text("\n".join([*lines, *root_env_lines]) + "\n", encoding="utf-8")
    dotenv = parse_env_file(root / ".env")

    key_file = tmp_path / "vps_key"
    key_file.write_text("dummy", encoding="utf-8")
    key_file.chmod(0o600)
    vps = VpsSshConfig(host="1.2.3.4", key_path=key_file, remote_dir="/opt/sandbox-dashboard")

    routes: list[str] = []

    def record_apex_route(**kwargs: object) -> tuple[bool, str]:
        routes.append(str(kwargs["host_api_route"]))
        return True, "Apex ok"

    monkeypatch.setattr(dashboard_deploy, "setup_reverse_proxy", record_apex_route)
    monkeypatch.setattr(dashboard_deploy, "sync_dashboard_to_vps", lambda *args, **kwargs: True)
    monkeypatch.setattr(dashboard_stack_deploy, "caddy_preflight", lambda *args, **kwargs: None)
    monkeypatch.setattr(dashboard_stack_deploy, "check_ssh_connection", lambda *args, **kwargs: True)
    monkeypatch.setattr(dashboard_stack_deploy, "check_remote_docker", lambda *args, **kwargs: (True, "Docker ok"))
    monkeypatch.setattr(dashboard_stack_deploy, "_write_remote_b64", lambda *args, **kwargs: (True, "ok"))
    monkeypatch.setattr(dashboard_stack_deploy, "execute_remote_dashboard_deploy", lambda *args, **kwargs: (0, ""))
    monkeypatch.setattr(dashboard_stack_deploy, "cleanup_legacy_staging_dashboard", lambda *args, **kwargs: None)
    monkeypatch.setattr(dashboard_stack_deploy, "cleanup_legacy_deployment_stack", lambda *args, **kwargs: False)
    monkeypatch.setattr(dashboard_deploy, "verify_public_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(dashboard_deploy, "_check_backend_version", lambda *args, **kwargs: None)

    code = dashboard_deploy.deploy_dashboard(
        vps,
        factory_root=root,
        dotenv=dotenv,
        dashboard_commit="a" * 40,
        ensure_images_fn=lambda stack, commit, **_kwargs: {
            "FACTORY_BACKEND_IMAGE": f"ghcr.io/example/factory-backend:sha-{commit}",
            "DASHBOARD_WEB_IMAGE": f"ghcr.io/example/dashboard-web:sha-{commit}",
        },
        stream=False,
    )

    assert code == 0
    assert len(routes) == 1, "the apex wiring should run exactly once"
    return routes[0]


def test_a_value_only_in_the_root_env_reaches_the_secrets_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    route = _apex_route(tmp_path, monkeypatch, [f"{KEY}={UPSTREAM}"])

    assert "path /secrets-api/*" in route
    assert f"reverse_proxy {UPSTREAM}" in route


@pytest.mark.parametrize("root_env_lines", [[], [f"{KEY}="], [f"{KEY}=   "]], ids=["unset", "empty", "whitespace"])
def test_an_unset_or_blank_value_omits_the_secrets_route_and_keeps_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, root_env_lines: list[str]
) -> None:
    route = _apex_route(tmp_path, monkeypatch, root_env_lines)

    assert "/secrets-api" not in route
    assert "@factory_host_api host api.apps.example.com" in route


def test_the_process_environment_overrides_the_root_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(KEY, OTHER_UPSTREAM)

    route = _apex_route(tmp_path, monkeypatch, [f"{KEY}={UPSTREAM}"])

    assert f"reverse_proxy {OTHER_UPSTREAM}" in route
    assert UPSTREAM not in route


def test_a_blank_process_value_falls_back_to_the_root_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(KEY, "  ")

    route = _apex_route(tmp_path, monkeypatch, [f"{KEY}={UPSTREAM}"])

    assert f"reverse_proxy {UPSTREAM}" in route
