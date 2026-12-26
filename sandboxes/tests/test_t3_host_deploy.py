"""Contracts for deploying the Factory Host's persistent T3 Code Server."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
import yaml

from sandbox import t3_host_deploy
from sandbox.deployments._ghcr import ensure_stack_images
from sandbox.infra_deploy import VpsSshConfig

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "sandboxes" / "t3-host" / "docker-compose.prod.yml"


def _config() -> VpsSshConfig:
    return VpsSshConfig(host="host.example", user="root", port=22, key_path=Path("/key"), remote_dir="/root")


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
        patch.object(t3_host_deploy, "check_ssh_connection", return_value=(True, "ok")),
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


def test_a_ghcr_refusal_exits_one_with_the_named_error_before_the_host_is_changed(monkeypatch, capsys):
    """Issue #935: a GHCR 401 at the image step prints the named error and returns 1, with no traceback."""
    monkeypatch.delenv("GHCR_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)

    def ghcr_refuses(stack, commit, *, env, log, **_unused):
        """The production image resolver's GHCR call, with GHCR answering 401 to the pull-token request."""
        refusing = httpx.MockTransport(lambda _request: httpx.Response(401))
        with httpx.Client(transport=refusing) as client:
            return ensure_stack_images(stack, commit, gh_token="ghp_rejected", env=env, log=log, http_client=client)

    with (
        patch.object(t3_host_deploy, "resolve_factory_root", return_value=ROOT),
        patch.object(t3_host_deploy, "parse_env_file", return_value={"APPS_BASE_DOMAIN": "apps.example"}),
        patch.object(t3_host_deploy, "resolve_vps_ssh_config", return_value=_config()),
        patch.object(t3_host_deploy, "check_ssh_connection", return_value=(True, "ok")),
        patch.object(t3_host_deploy, "check_remote_docker", return_value=(True, "ok")),
        patch.object(t3_host_deploy, "caddy_preflight", return_value=None),
        patch.object(t3_host_deploy, "resolve_or_build_stack_images", side_effect=ghcr_refuses),
        patch.object(t3_host_deploy, "_sync_sources", return_value=True) as sync,
    ):
        code = t3_host_deploy.main(["--host", "host.example", "--commit", "a" * 40])

    assert code == 1
    sync.assert_not_called()
    err = capsys.readouterr().err
    assert "GHCR refused access to" in err
    assert "(HTTP 401)" in err
    assert "Factory Settings → Deployment → Deploy Core Deployment Stack" in err
    assert "Traceback" not in err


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
    monkeypatch.delenv("GHCR_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)

    def ghcr_fails(request: httpx.Request) -> httpx.Response:
        if status is None:
            raise httpx.ConnectError("connection refused")
        return httpx.Response(status)

    def ghcr_registry_fails(stack, commit, *, env, log, **_unused):
        """The production image resolver's GHCR call, with GHCR failing the pull-token request."""
        with httpx.Client(transport=httpx.MockTransport(ghcr_fails)) as client:
            return ensure_stack_images(stack, commit, gh_token="ghp_rejected", env=env, log=log, http_client=client)

    with (
        patch.object(t3_host_deploy, "resolve_factory_root", return_value=ROOT),
        patch.object(t3_host_deploy, "parse_env_file", return_value={"APPS_BASE_DOMAIN": "apps.example"}),
        patch.object(t3_host_deploy, "resolve_vps_ssh_config", return_value=_config()),
        patch.object(t3_host_deploy, "check_ssh_connection", return_value=(True, "ok")),
        patch.object(t3_host_deploy, "check_remote_docker", return_value=(True, "ok")),
        patch.object(t3_host_deploy, "caddy_preflight", return_value=None),
        patch.object(t3_host_deploy, "resolve_or_build_stack_images", side_effect=ghcr_registry_fails),
        patch.object(t3_host_deploy, "_sync_sources", return_value=True) as sync,
    ):
        code = t3_host_deploy.main(["--host", "host.example", "--commit", "a" * 40])

    assert code == 1
    sync.assert_not_called()
    err = capsys.readouterr().err
    lines = err.splitlines()
    assert len(lines) == 1 and lines[0].startswith("❌")
    assert named in lines[0]
    assert "Traceback" not in err
    assert "ghp_rejected" not in err
