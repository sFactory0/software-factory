"""The Live Factory deploy proves public usage routing after it wires the apex route (ADR 0215, decision 2).

The three public requests of verify_public_usage are replaced at httpx, so no test reaches the network or mints a writer token.
"""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from sandbox import dashboard_deploy
from sandbox.deployments import _usage_canary
from sandbox.infra_deploy import VpsSshConfig

COMMIT = "a" * 40
ORIGIN = "https://api.apps.example.com"
DOTENV = {
    "APPS_BASE_DOMAIN": "apps.example.com",
    "CLOUDFLARE_DNS_API_TOKEN": "cf-tok",
    "GH_TOKEN": "ghp_runtime",
    "WEB_UI_USERNAME": "admin",
    "WEB_UI_PASSWORD": "secret",
    "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
}


def _script_public_requests(monkeypatch, events, *, token=200, manifest=200, upload=400):
    """Answers the three requests verify_public_usage makes; a status other than the passing one fails that step."""

    def post(url, **kwargs):
        assert url.endswith("/api/t3-usage/tokens"), url
        events.append(f"POST {url} auth={kwargs['auth']}")
        if token != 200:
            return httpx.Response(token, text="stub body", request=httpx.Request("POST", url))
        return httpx.Response(200, json={"T3_USAGE_TOKEN": "writer-token"}, request=httpx.Request("POST", url))

    def get(url, **_kwargs):
        assert url.endswith("/api/t3-usage/manifest"), url
        events.append(f"GET {url}")
        if manifest != 200:
            return httpx.Response(manifest, text="stub body", request=httpx.Request("GET", url))
        return httpx.Response(200, json={"layout": "records-1", "files": []}, request=httpx.Request("GET", url))

    def put(url, **_kwargs):
        assert "/api/t3-usage/files/cache/deltas/deployment-canary-" in url, url
        events.append(f"PUT {url}")
        return httpx.Response(upload, text="stub body", request=httpx.Request("PUT", url))

    monkeypatch.setattr(_usage_canary.httpx, "post", post)
    monkeypatch.setattr(_usage_canary.httpx, "get", get)
    monkeypatch.setattr(_usage_canary.httpx, "put", put)


def _deploy_live(tmp_path: Path, events: list[str], *, dotenv: dict[str, str] = DOTENV) -> int:
    """Runs the Live Factory deploy with every remote step stubbed; events record the apex route and legacy cleanup."""
    source = tmp_path / "dashboard"
    source.mkdir()
    (source / "deploy.sh").touch()
    (source / "docker-compose.stack.yml").touch()
    key_file = tmp_path / "vps_key"
    key_file.write_text("dummy", encoding="utf-8")
    key_file.chmod(0o600)
    vps = VpsSshConfig(host="1.2.3.4", key_path=key_file, remote_dir="/opt/sandbox-dashboard")

    def wire_apex(**_kwargs):
        events.append("route")
        return True, "Apex ok"

    def legacy_cleanup(*_args, **_kwargs):
        events.append("cleanup")

    with (
        patch.dict(os.environ, dotenv, clear=True),
        patch("sandbox.dashboard_stack_deploy.caddy_preflight", return_value=None),
        patch("sandbox.dashboard_stack_deploy.check_ssh_connection", return_value=True),
        patch("sandbox.dashboard_stack_deploy.check_remote_docker", return_value=(True, "Docker ok")),
        patch("sandbox.dashboard_deploy.sync_dashboard_to_vps", return_value=True),
        patch("sandbox.dashboard_stack_deploy._write_remote_b64", return_value=(True, "ok")),
        patch("sandbox.dashboard_stack_deploy.execute_remote_dashboard_deploy", return_value=(0, "")),
        patch("sandbox.dashboard_deploy.setup_reverse_proxy", side_effect=wire_apex),
        patch("sandbox.dashboard_stack_deploy.cleanup_legacy_deployment_stack", return_value=False),
        patch("sandbox.dashboard_stack_deploy.cleanup_legacy_staging_dashboard", side_effect=legacy_cleanup),
    ):
        return dashboard_deploy.deploy_dashboard(
            vps,
            factory_root=tmp_path,
            dotenv=dict(dotenv),
            dashboard_commit=COMMIT,
            ensure_images_fn=lambda stack, commit, **_kw: {
                "FACTORY_BACKEND_IMAGE": f"ghcr.io/example/factory-backend:sha-{commit}",
            },
            stream=False,
        )


def test_a_passing_usage_canary_lets_the_live_deploy_finish(tmp_path, monkeypatch, capsys):
    events: list[str] = []
    _script_public_requests(monkeypatch, events)

    code = _deploy_live(tmp_path, events)

    assert code == 0
    assert events[0] == "route", "the canary must run after the apex route is wired"
    assert events[1] == f"POST {ORIGIN}/api/t3-usage/tokens auth=('admin', 'secret')"
    assert events[2] == f"GET {ORIGIN}/api/t3-usage/manifest"
    assert events[3].startswith(f"PUT {ORIGIN}/api/t3-usage/files/cache/deltas/deployment-canary-")
    assert events[4:] == ["cleanup"], "the deploy finishes only after the canary passes"
    assert f"verified at {ORIGIN}" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("scripted", "failed_step"),
    [
        ({"token": 401}, "token request failed (HTTP 401)"),
        ({"manifest": 401}, "manifest did not reach the Factory Backend (HTTP 401)"),
        ({"upload": 401}, "upload contract failed (HTTP 401)"),
    ],
    ids=["token", "manifest", "upload"],
)
def test_a_failing_usage_canary_exits_1_before_the_legacy_cleanup(
    tmp_path, monkeypatch, capsys, scripted, failed_step,
):
    events: list[str] = []
    _script_public_requests(monkeypatch, events, **scripted)

    with patch.object(dashboard_deploy, "USAGE_CANARY_DEADLINE_SECONDS", 0.0):
        code = _deploy_live(tmp_path, events)

    assert code == 1
    assert events[0] == "route"
    assert "cleanup" not in events
    assert failed_step in capsys.readouterr().err


def test_the_usage_canary_retries_three_seconds_apart_until_routing_verifies():
    attempts: list[str] = []
    sleeps: list[float] = []

    def canary_not_routed_yet(origin, auth, *, timeout):
        attempts.append(origin)
        if len(attempts) < 3:
            raise _usage_canary.UsageIngressError("manifest did not reach the Factory Backend (HTTP 502)")

    with patch.object(dashboard_deploy, "verify_public_usage", side_effect=canary_not_routed_yet):
        dashboard_deploy._verify_usage_canary(ORIGIN, ("admin", "secret"), deadline_seconds=120.0, sleep=sleeps.append)

    assert attempts == [ORIGIN, ORIGIN, ORIGIN]
    assert sleeps == [3.0, 3.0]


def test_a_transport_error_becomes_a_deploy_failure_not_an_uncaught_exception():
    def unreachable(origin, auth, *, timeout):
        raise httpx.ConnectError("connection refused")

    with (
        patch.object(dashboard_deploy, "verify_public_usage", side_effect=unreachable),
        pytest.raises(RuntimeError, match="did not verify at https://api.apps.example.com: connection refused"),
    ):
        dashboard_deploy._verify_usage_canary(ORIGIN, ("admin", "secret"), deadline_seconds=0.0, sleep=lambda _s: None)


def test_the_canary_targets_the_configured_factory_host_api_origin(tmp_path, monkeypatch):
    events: list[str] = []
    _script_public_requests(monkeypatch, events)
    dotenv = {**DOTENV, "FACTORY_HOST_API_ORIGIN": "https://factory-host.example.net"}

    code = _deploy_live(tmp_path, events, dotenv=dotenv)

    assert code == 0
    assert events[1] == "POST https://factory-host.example.net/api/t3-usage/tokens auth=('admin', 'secret')"
