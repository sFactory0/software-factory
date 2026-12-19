"""The commands are reachable from the CLI, and `projects verify` stops early when the Factory Host key is not pinned."""

import ast
from pathlib import Path
import sys

import pytest

from host_key_support import FakeStore, HOST, known_hosts_line
from sandbox.host_key import _store
from sandbox.projects._verify_cli import check_deploy_environment
from sandbox.projects._verify_report import VerifyFailure

pytestmark = pytest.mark.slow_sandbox


ROOT = Path(__file__).resolve().parents[3]
DIRECT_SSH_ALLOWLIST = {"sandboxes/sandbox/_infra_helpers.py"}


def _builds_direct_ssh_argv(source: str) -> bool:
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
            first = node.elts[0]
            if isinstance(first, ast.Constant) and first.value == "ssh":
                return True
    return False


@pytest.mark.parametrize("group, module, attribute", [
    ("host", "sandbox.host_key._pin_cli", "main"),
    ("doctor", "sandbox.host_key._doctor", "main"),
])
def test_modal_sandbox_dispatches_host_and_doctor(monkeypatch, group, module, attribute):
    import importlib

    from sandbox import main as cli_main

    seen = {}
    monkeypatch.setattr(importlib.import_module(module), attribute, lambda argv: seen.setdefault("argv", argv) and 7)
    monkeypatch.setattr(sys, "argv", ["modal-sandbox", group, "something"])
    with pytest.raises(SystemExit) as raised:
        cli_main.main()
    assert raised.value.code == 7 and seen["argv"] == ["something"]


def test_help_lists_the_new_commands(capsys):
    from sandbox.cli import create_parser

    help_text = create_parser().format_help()
    assert "modal-sandbox host pin" in help_text and "modal-sandbox doctor credentials" in help_text


@pytest.fixture
def deploy_root(tmp_path, monkeypatch):
    key = tmp_path / "key"
    key.write_text("not-a-real-key\n")
    key.chmod(0o600)
    (tmp_path / ".env").write_text(f"FACTORY_HOST_SSH_HOST={HOST}\nFACTORY_HOST_SSH_KEY={key}\nAPPS_BASE_DOMAIN=apps.example.test\n")
    for name in ("FACTORY_HOST_SSH_HOST", "FACTORY_HOST_SSH_KEY", "FACTORY_HOST_SSH_PRIVATE_KEY", "FACTORY_HOST_SSH_PORT",
                 "RESOURCE_PLANE_SSH_HOST", "RESOURCE_PLANE_SSH_KEY", "RESOURCE_PLANE_SSH_PRIVATE_KEY", "RESOURCE_PLANE_SSH_PORT",
                 "DEPLOYMENT_HOST_SSH_HOST", "DEPLOYMENT_HOST_SSH_KEY", "DEPLOYMENT_HOST_SSH_USER", "DEPLOYMENT_HOST_SSH_PORT",
                 "APPS_BASE_DOMAIN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("sandbox.projects._verify_cli.resolve_factory_credentials", lambda **kwargs: None)
    return tmp_path


def test_verify_preflight_stops_before_the_gate_when_the_key_is_not_pinned(deploy_root, monkeypatch):
    monkeypatch.setattr(_store, "open_store", lambda: FakeStore(None))
    with pytest.raises(VerifyFailure) as raised:
        check_deploy_environment({}, deploy_root)
    assert raised.value.stage == "preflight" and "modal-sandbox host pin" in str(raised.value)


def test_verify_preflight_passes_when_the_key_is_pinned(deploy_root, monkeypatch):
    monkeypatch.setattr(_store, "open_store", lambda: FakeStore(known_hosts_line(HOST, "ssh-ed25519", 1) + "\n"))
    check_deploy_environment({}, deploy_root)


def test_direct_ssh_detector_flags_raw_ssh_lists_only():
    assert _builds_direct_ssh_argv('subprocess.run(["ssh", "-p", "22", host])')
    assert _builds_direct_ssh_argv('cmd = ("ssh", host)')
    assert not _builds_direct_ssh_argv('cmd = f"ssh -i ~/.ssh/modal_sandbox -p {port} root@{host}"')
    assert not _builds_direct_ssh_argv('KEY_TYPES = ("ssh-ed25519", "ssh-rsa")')


def test_all_production_ssh_invocations_use_build_ssh_cmd():
    direct_callers = set()
    for path in (ROOT / "sandboxes" / "sandbox").rglob("*.py"):
        if _builds_direct_ssh_argv(path.read_text(encoding="utf-8")):
            direct_callers.add(path.relative_to(ROOT).as_posix())
    assert direct_callers == DIRECT_SSH_ALLOWLIST, (
        f"Factory Host SSH must use build_ssh_cmd so host keys are checked: {sorted(direct_callers ^ DIRECT_SSH_ALLOWLIST)}"
    )
