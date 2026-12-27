"""Contracts for deploying the Factory Host's persistent T3 Code Server.

Issue #1014: `check_ssh_connection` returns a bool, and a GHCR_TOKEN alone must verify the images before the host
changes. The GHCR and GitHub transport is offline (httpx.MockTransport); the production token selection and gate run.
"""

from __future__ import annotations

import base64
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
import yaml

from sandbox import t3_host_deploy
from sandbox.deployments import _ghcr
from sandbox.deployments._ghcr import (
    GhcrDispatchUnavailableError,
    ensure_stack_images,
    resolve_or_build_stack_images,
)
from sandbox.infra_deploy import VpsSshConfig

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "sandboxes" / "t3-host" / "docker-compose.prod.yml"
COMMIT = "a" * 40
RUN_SUCCEEDED = {
    "id": 77, "status": "completed", "conclusion": "success",
    "created_at": "2099-01-01T00:00:00Z", "html_url": "https://github.com/YoungMahesh/software-factory/actions/runs/77",
}


@pytest.fixture(autouse=True)
def no_legacy_deployment_cleanup(monkeypatch):
    monkeypatch.setattr(t3_host_deploy, "cleanup_legacy_deployment_stack", lambda *a, **k: False)


def _config() -> VpsSshConfig:
    return VpsSshConfig(host="host.example", user="root", port=22, key_path=Path("/key"), remote_dir="/root")


def _basic(token: str) -> str:
    return "Basic " + base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")


def _lift_the_pytest_guard_offline(monkeypatch, handler) -> None:
    """Sends the production GHCR gate's ensure_stack_images call to the offline handler, with a fake clock.

    resolve_or_build_stack_images skips verification while pytest is loaded. This lifts that guard only (a sys.modules
    copy without pytest, as test_image_workflow_errors.py does); the token selection and the image path are production.
    """
    now = {"t": 0.0}

    def sleep(seconds: float) -> None:
        now["t"] += seconds

    def ensure_stack_images_offline(stack, commit, **kwargs):
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            return ensure_stack_images(
                stack, commit, http_client=client, timeout_secs=5, poll_interval=2.0,
                clock_fn=lambda: now["t"], sleep_fn=sleep, **kwargs,
            )

    guard_free_modules = {name: module for name, module in sys.modules.items() if name != "pytest"}
    monkeypatch.setattr(_ghcr, "ensure_stack_images", ensure_stack_images_offline)
    monkeypatch.setattr(_ghcr, "sys", SimpleNamespace(modules=guard_free_modules))


def _run_main_through_the_gate(monkeypatch, handler, *, tokens: dict[str, str]):
    """Runs infra t3-host through the real token selection and GHCR gate; the host steps after the image are patched."""
    monkeypatch.delenv("GHCR_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    for name, value in tokens.items():
        monkeypatch.setenv(name, value)
    _lift_the_pytest_guard_offline(monkeypatch, handler)
    with (
        patch.object(t3_host_deploy, "resolve_factory_root", return_value=ROOT),
        patch.object(t3_host_deploy, "parse_env_file", return_value={"APPS_BASE_DOMAIN": "apps.example"}),
        patch.object(t3_host_deploy, "resolve_vps_ssh_config", return_value=_config()),
        patch.object(t3_host_deploy, "check_ssh_connection", return_value=True),
        patch.object(t3_host_deploy, "check_remote_docker", return_value=(True, "ok")),
        patch.object(t3_host_deploy, "caddy_preflight", return_value=None),
        patch.object(t3_host_deploy, "_sync_sources", return_value=True) as sync,
    ):
        code = t3_host_deploy.main(["--host", "host.example", "--commit", COMMIT])
    return code, sync


def test_compose_keeps_the_host_state_private_and_reachable_on_the_internal_network():
    compose = yaml.safe_load(COMPOSE.read_text())
    service = compose["services"]["t3-host"]

    assert "ports" not in service
    assert service["networks"] == ["dbhost-network"]
    assert compose["networks"]["dbhost-network"]["external"] is True
    assert "./state:/state" in service["volumes"]
    assert "/var/run/docker.sock:/var/run/docker.sock" in service["volumes"]
    assert (
        service["environment"]["T3_HOST_PUBLIC_URL"]
        == "https://t3.${APPS_BASE_DOMAIN:?set APPS_BASE_DOMAIN}"
    )


def test_deploy_writes_the_pinned_image_and_wires_the_host_route():
    with (
        patch.dict(os.environ, {"APPS_BASE_DOMAIN": "apps.example"}),
        patch.object(t3_host_deploy, "check_ssh_connection", return_value=True),
        patch.object(t3_host_deploy, "check_remote_docker", return_value=(True, "ok")),
        patch.object(t3_host_deploy, "caddy_preflight", return_value=None),
        patch.object(t3_host_deploy, "_sync_sources", return_value=True) as sync,
        patch.object(
            t3_host_deploy, "_write_remote_b64", return_value=(True, "ok")
        ) as write_env,
        patch.object(
            t3_host_deploy.subprocess, "run", return_value=SimpleNamespace(returncode=0)
        ) as run,
        patch.object(
            t3_host_deploy, "ensure_app_caddy_route", return_value=(True, "routed")
        ) as route,
        patch.object(
            t3_host_deploy,
            "_resolve_image",
            return_value="ghcr.io/acme/t3-host:sha-abc",
        ),
    ):
        code = t3_host_deploy.deploy_t3_host(
            _config(),
            factory_root=ROOT,
            dotenv={"APPS_BASE_DOMAIN": "apps.example"},
            log_cb=lambda _message: None,
        )

    assert code == 0
    sync.assert_called_once()
    assert "T3_HOST_IMAGE=ghcr.io/acme/t3-host:sha-abc" in write_env.call_args.args[2]
    assert "T3_HOST_PUBLIC_URL=https://t3.apps.example" in write_env.call_args.args[2]
    assert "docker compose -p t3-host" in run.call_args.args[0][-1]
    route.assert_called_once_with(
        _config(), "t3-host", "t3.apps.example", "t3-host:3775"
    )


def test_a_failed_ssh_check_is_a_bool_refusal_that_reaches_no_remote_step(capsys):
    """Issue #1014: check_ssh_connection returns a bool; False returns 1 before Docker, the image or the host change."""
    with (
        patch.object(t3_host_deploy, "check_ssh_connection", return_value=False) as ssh,
        patch.object(t3_host_deploy, "check_remote_docker") as docker,
        patch.object(t3_host_deploy, "_resolve_image") as resolve,
    ):
        code = t3_host_deploy.deploy_t3_host(
            _config(), factory_root=ROOT, dotenv={"APPS_BASE_DOMAIN": "apps.example"},
        )

    assert code == 1
    ssh.assert_called_once()
    docker.assert_not_called()
    resolve.assert_not_called()
    err = capsys.readouterr().err
    assert "❌ SSH check failed for root@host.example:22." in err
    assert "Traceback" not in err


def _refuse_the_pull_token(seen: list[str | None]):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/token", f"unexpected request: {request.method} {request.url}"
        seen.append(request.headers.get("authorization"))
        return httpx.Response(401)
    return handler


@pytest.mark.parametrize(
    "tokens",
    [{"GHCR_TOKEN": "ghp_rejected"}, {"GH_TOKEN": "ghp_rejected"}],
    ids=["ghcr-token-only", "gh-token-only"],
)
def test_a_ghcr_refusal_exits_one_with_the_named_error_before_the_host_is_changed(monkeypatch, capsys, tokens):
    """Issues #935 and #1014: a GHCR 401 at the image step prints the named error and returns 1, with no traceback.

    GHCR_TOKEN alone is verified too: the pull-token request carries it, so the refusal comes before any host change.
    """
    pull_authorizations: list[str | None] = []
    code, sync = _run_main_through_the_gate(monkeypatch, _refuse_the_pull_token(pull_authorizations), tokens=tokens)

    assert code == 1
    sync.assert_not_called()
    assert pull_authorizations == [_basic("ghp_rejected")]
    err = capsys.readouterr().err
    assert "GHCR refused access to" in err
    assert "(HTTP 401)" in err
    assert "Set GHCR_TOKEN or GH_TOKEN with read:packages access to private GHCR images" in err
    assert "Traceback" not in err
    assert "ghp_rejected" not in err


@pytest.mark.parametrize(
    ("status", "named"),
    [
        (503, "software-factory-factory-backend (HTTP 503)"),
        (429, "software-factory-factory-backend (HTTP 429)"),
        (None, "software-factory-factory-backend (ConnectError)"),
    ],
    ids=["503", "429", "connect"],
)
def test_a_ghcr_registry_failure_exits_one_with_one_named_line_before_the_host_is_changed(
    monkeypatch, capsys, status, named
):
    """Issue #972: a GHCR 503, 429 or connect error at the image step prints one named line and returns 1, no traceback."""

    def ghcr_fails(request: httpx.Request) -> httpx.Response:
        if status is None:
            raise httpx.ConnectError("connection refused")
        return httpx.Response(status)

    code, sync = _run_main_through_the_gate(monkeypatch, ghcr_fails, tokens={"GH_TOKEN": "ghp_rejected"})

    assert code == 1
    sync.assert_not_called()
    err = capsys.readouterr().err
    lines = err.splitlines()
    assert len(lines) == 1 and lines[0].startswith("❌")
    assert named in lines[0]
    assert "Traceback" not in err
    assert "ghp_rejected" not in err


def test_missing_images_with_only_a_ghcr_token_are_one_named_line_not_a_runtime_error(monkeypatch, capsys):
    """Issue #1014: GHCR_TOKEN verifies the images (pull-token and manifest requests, never a dispatch). Missing
    images with no GH_TOKEN to dispatch the build are a named refusal, so the host is not changed."""
    methods: list[str] = []

    def images_absent(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        if request.url.path == "/token":
            return httpx.Response(200, json={"token": "pull"})
        if request.method == "HEAD":
            return httpx.Response(404)
        raise AssertionError(f"no workflow may be dispatched without GH_TOKEN: {request.method} {request.url}")

    code, sync = _run_main_through_the_gate(monkeypatch, images_absent, tokens={"GHCR_TOKEN": "ghp_pull"})

    assert code == 1
    sync.assert_not_called()
    assert set(methods) == {"GET", "HEAD"}
    err = capsys.readouterr().err
    lines = err.splitlines()
    assert len(lines) == 1 and lines[0].startswith("❌")
    assert "GH_TOKEN is not configured to dispatch GitHub Actions build." in lines[0]
    assert "Traceback" not in err
    assert "ghp_pull" not in err


def test_the_pull_takes_ghcr_token_and_the_dispatch_takes_gh_token_alone(monkeypatch):
    """Issue #1014: with both tokens set, pull and manifest requests carry GHCR_TOKEN and the dispatch carries GH_TOKEN."""
    authorizations: list[tuple[str, str, str | None]] = []
    state = {"dispatched": False}

    def handler(request: httpx.Request) -> httpx.Response:
        authorizations.append((request.method, request.url.path, request.headers.get("authorization")))
        if request.url.path == "/token":
            return httpx.Response(200, json={"token": "pull"})
        if request.method == "HEAD":
            return httpx.Response(200 if state["dispatched"] else 404)
        if request.method == "POST":
            state["dispatched"] = True
            return httpx.Response(204)
        if request.method == "GET" and request.url.path.endswith("/runs"):
            return httpx.Response(200, json={"workflow_runs": [RUN_SUCCEEDED]})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    monkeypatch.delenv("GHCR_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    _lift_the_pytest_guard_offline(monkeypatch, handler)
    images = resolve_or_build_stack_images(
        "dashboard", COMMIT, env={"GHCR_TOKEN": "ghp_pull", "GH_TOKEN": "ghp_dispatch"}, log=lambda _message: None,
    )

    assert images
    assert {auth for _m, path, auth in authorizations if path == "/token"} == {_basic("ghp_pull")}
    assert {auth for method, _p, auth in authorizations if method == "HEAD"} == {"Bearer pull"}
    assert {auth for method, _p, auth in authorizations if method == "POST"} == {"Bearer ghp_dispatch"}


def test_the_named_dispatch_refusal_keeps_the_runtime_error_base_that_existing_callers_catch():
    assert issubclass(GhcrDispatchUnavailableError, RuntimeError)
