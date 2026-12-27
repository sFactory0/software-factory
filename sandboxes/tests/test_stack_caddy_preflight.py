"""Stacks that publish a route through Host Ingress Proxy refuse before they change the host while Caddy is not running."""

from pathlib import Path
from unittest.mock import patch

from sandbox import t3_host_deploy
from sandbox._dashboard_env import DASHBOARD_TARGET
from sandbox._infra_helpers import VpsSshConfig
from sandbox.caddy_deploy import caddy_preflight
from sandbox.dashboard_stack_deploy import deploy_vps_nextjs_stack

CONFIG = VpsSshConfig(host="factory-host.test", key_path=Path("/nonexistent/key"))
NOT_RUNNING = (False, "Caddy container 'caddy' is not running or missing.")
BOOTSTRAP_HINT = "modal-sandbox infra caddy --bootstrap --wildcard"


def _caddy(state):
    return patch("sandbox.caddy_deploy.check_caddy_running", return_value=state)


def test_the_preflight_passes_when_caddy_is_running():
    with _caddy((True, "Caddy container 'caddy' is running.")):
        assert caddy_preflight(CONFIG) is None


def test_the_preflight_names_the_bootstrap_command_when_caddy_is_not_running():
    with _caddy(NOT_RUNNING):
        refusal = caddy_preflight(CONFIG)

    assert "not running or missing" in refusal
    assert BOOTSTRAP_HINT in refusal


def test_a_web_stack_does_not_sync_or_wire_its_route_while_caddy_is_not_running(tmp_path):
    synced = []
    wired = []
    messages = []

    with _caddy(NOT_RUNNING):
        code = deploy_vps_nextjs_stack(
            CONFIG,
            DASHBOARD_TARGET,
            stack_key="dashboard",
            sync_fn=lambda *args: synced.append(args) or True,
            find_source_fn=lambda _=None: tmp_path,
            wire_caddy_fn=lambda *args: wired.append(args) or (True, "wired"),
            factory_root=tmp_path,
            dotenv={},
            stream=False,
            log_cb=messages.append,
        )

    assert code == 1
    assert synced == []
    assert wired == []
    assert any(BOOTSTRAP_HINT in message for message in messages)


def test_the_t3_host_makes_no_remote_change_while_caddy_is_not_running(tmp_path):
    remote_changes = []
    messages = []

    with (
        patch.object(t3_host_deploy, "check_ssh_connection", return_value=True),
        patch.object(t3_host_deploy, "check_remote_docker", return_value=(True, "ok")),
        patch.object(t3_host_deploy, "_resolve_image", side_effect=lambda *a, **k: remote_changes.append("image")),
        patch.object(t3_host_deploy, "_sync_sources", side_effect=lambda *a, **k: remote_changes.append("sync")),
        patch.object(t3_host_deploy.subprocess, "run", side_effect=lambda *a, **k: remote_changes.append("run")),
        _caddy(NOT_RUNNING),
    ):
        code = t3_host_deploy.deploy_t3_host(
            CONFIG,
            factory_root=tmp_path,
            dotenv={"APPS_BASE_DOMAIN": "apps.example"},
            log_cb=lambda message, err=False: messages.append(message),
        )

    assert code == 1
    assert remote_changes == []
    assert any(BOOTSTRAP_HINT in message for message in messages)
