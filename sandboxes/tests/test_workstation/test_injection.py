from __future__ import annotations

import json
import tomllib
from types import SimpleNamespace

import pytest

from sandbox.agent_config._compiler import (
    CLAUDE_PATH,
    CODEX_PATH,
    OPENCODE_PATH,
    compile_files,
    install_modal_context,
)
from sandbox.agent_config._core import load_default
from sandbox.host_config import SandboxLimits, workstation_resources
from sandbox.workstation import WorkstationContext


def _context() -> WorkstationContext:
    return WorkstationContext(
        kind="modal-sandbox",
        backend="modal",
        isolation="gvisor",
        sandbox_id="box-1",
        repository="sFactory0/software-factory",
        manifest_version=1,
        manifest_digest="abc123",
        capabilities=("browser", "t3"),
        access={"github": "available"},
    )


def test_compile_files_writes_the_context_files_and_each_managed_agent_instruction():
    files = compile_files(load_default(), workstation=_context())
    assert json.loads(files["/etc/factory/workstation.json"])["sandbox_id"] == "box-1"
    assert "Modal gVisor Sandbox" in files["/etc/factory/workstation.md"]

    codex = tomllib.loads(files[CODEX_PATH])
    assert "Modal gVisor Sandbox" in codex["developer_instructions"]
    assert "manifest" in codex["developer_instructions"].lower()

    assert "Modal gVisor Sandbox" in files[CLAUDE_PATH]
    opencode = json.loads(files[OPENCODE_PATH])
    assert "/etc/factory/workstation.md" in opencode["instructions"]


def test_compile_files_without_a_workstation_keeps_the_existing_managed_paths():
    files = compile_files(load_default())
    assert set(files) == {
        CODEX_PATH,
        CLAUDE_PATH,
        "/etc/claude-code/managed-settings.json",
        "/run/factory/t3-defaults.json",
        OPENCODE_PATH,
    }
    assert "instructions" not in json.loads(files[OPENCODE_PATH])


@pytest.mark.parametrize(("delivered", "expected"), [(True, "available"), (False, "none")])
def test_modal_context_declares_the_factory_host_access_the_launch_delivered(delivered, expected):
    request = SimpleNamespace(
        vm=False, from_snapshot=None, no_cloudflare=True,
        modal=False, react_native=False, sops=False, xfce=False,
    )
    env: dict[str, str] = {}
    files = install_modal_context(
        env, load_default(), request=request, sandbox_name="box-1",
        repository="sFactory0/software-factory", has_github=True,
        effects_env={}, has_t3=True, has_factory_host=delivered,
        resources=workstation_resources(SandboxLimits(cpu=6, memory_mib=24576), backend="modal"),
    )
    assert env["WORKSTATION_ACCESS_FACTORY_HOST"] == expected
    document = json.loads(files["/etc/factory/workstation.json"])
    assert document["access"]["factory_host"] == expected
    assert f"factory_host={expected}" in files["/etc/factory/workstation.md"]
