"""The host and doctor commands are reachable from the CLI and all production SSH use build_ssh_cmd."""

import ast
from pathlib import Path
import sys

import pytest

pytestmark = pytest.mark.slow_sandbox


ROOT = Path(__file__).resolve().parents[3]
DIRECT_SSH_ALLOWLIST = {
    "sandboxes/sandbox/_infra_helpers.py",
    # The host-managed sandbox helpers connect to a launched sandbox with its launch-scoped key.
    "sandboxes/sandbox/sandbox_ssh_cli.py",
    "sandboxes/sandbox/sandbox_ssh_remote.py",
}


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
    assert "modal-sandbox projects" not in help_text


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
