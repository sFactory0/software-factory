"""The Secrets Store deploy templates agree with each other, the route generator and the runbook (ADR 0241, issue #906).

Caddy runs in a container on dbhost-network, so its upstream must be the bridge address the systemd unit binds. Loopback
inside that container reaches nothing on the Factory Host.
"""

from __future__ import annotations

from pathlib import Path
import re
import shlex

from sandbox.host_api._caddy import render_host_api_route
import pytest

pytestmark = pytest.mark.slow_sandbox

REPO_ROOT = Path(__file__).resolve().parents[3]
DEPLOY_DIR = REPO_ROOT / "secrets-stack" / "store-api" / "deploy"
RUNBOOK = REPO_ROOT / "secrets-stack" / "README.md"
ENVIRONMENT_REFERENCE = REPO_ROOT / "docs" / "reference" / "environment.md"
ORIGIN = "https://api.apps.example.com"

# The live Factory Host values from issue #906: the dbhost-network bridge address and the Store API port.
BRIDGE_ADDRESS = "172.24.0.1"
PORT = 8790
UPSTREAM = f"{BRIDGE_ADDRESS}:{PORT}"
VENV_UVICORN = "/opt/secrets-stack/venv/bin/uvicorn"


def _unit_value(name: str) -> str:
    """The value of the single `name=` directive in the systemd unit; comment lines never match."""
    text = (DEPLOY_DIR / "secrets-store-api.service").read_text(encoding="utf-8")
    values = [line.partition("=")[2] for line in text.splitlines() if line.startswith(f"{name}=")]
    assert len(values) == 1, f"the unit must hold exactly one {name}= directive"
    return values[0]


def _exec_argv() -> list[str]:
    return shlex.split(_unit_value("ExecStart"))


def _bind_address() -> str:
    argv = _exec_argv()
    return f"{argv[argv.index('--host') + 1]}:{argv[argv.index('--port') + 1]}"


def _caddy_upstream() -> str:
    text = (DEPLOY_DIR / "caddy-secrets-api.caddy").read_text(encoding="utf-8")
    match = re.search(r"^\s*reverse_proxy\s+(\S+)\s*$", text, flags=re.MULTILINE)
    assert match, "the Caddy route must name one reverse_proxy upstream"
    return match.group(1)


def _runbook_install_step() -> str:
    text = RUNBOOK.read_text(encoding="utf-8")
    start = text.index("1. **Install the Store API**")
    return text[start : text.index("2. **Create the Vercel project**", start)]


def _environment_row() -> str:
    lines = ENVIRONMENT_REFERENCE.read_text(encoding="utf-8").splitlines()
    rows = [line for line in lines if line.startswith("| `SECRETS_STORE_UPSTREAM` |")]
    assert len(rows) == 1, "docs/reference/environment.md must document SECRETS_STORE_UPSTREAM in one row"
    return rows[0]


def test_the_unit_binds_the_bridge_address_and_port_never_loopback_or_all_interfaces() -> None:
    assert _bind_address() == UPSTREAM


def test_the_unit_runs_the_uvicorn_of_the_secrets_venv() -> None:
    assert _exec_argv()[0] == VENV_UVICORN


def test_the_unit_starts_after_docker_because_the_bridge_address_exists_only_while_docker_runs() -> None:
    assert "docker.service" in _unit_value("After").split()


def test_the_caddy_upstream_is_the_same_address_the_unit_binds() -> None:
    assert _caddy_upstream() == _bind_address()


def test_the_caddy_upstream_is_the_bridge_address_because_caddy_runs_in_a_container() -> None:
    assert _caddy_upstream() == UPSTREAM


def test_the_route_generator_emits_the_upstream_and_prefix_strip_the_caddy_template_names() -> None:
    template = (DEPLOY_DIR / "caddy-secrets-api.caddy").read_text(encoding="utf-8")
    rendered = render_host_api_route(ORIGIN, secrets_store_upstream=_caddy_upstream())

    assert "handle_path /secrets-api/*" in template
    assert "path /secrets-api/*" in rendered
    assert "uri strip_prefix /secrets-api" in rendered
    assert f"reverse_proxy {_caddy_upstream()}" in rendered


def test_the_runbook_installs_the_venv_and_checks_health_on_the_bind_address() -> None:
    step = _runbook_install_step()

    assert "/opt/secrets-stack/venv" in step
    assert f"http://{UPSTREAM}/health" in step


def test_the_environment_reference_documents_the_upstream_the_templates_use() -> None:
    assert UPSTREAM in _environment_row()
