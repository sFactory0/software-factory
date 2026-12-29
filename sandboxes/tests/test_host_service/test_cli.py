"""Host-service CLI parser, help, status output, and main.py dispatch tests (ADR 0248)."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import pytest

from sandbox import main as sandbox_main
from sandbox.host_service import _cli as host_service_cli
from sandbox.host_service._transport import HostServiceError

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def reserved(monkeypatch):
    seen = []

    def fake_run_reserved(scope, purpose, call, *, config=None):
        seen.append((scope, purpose, config))
        return call()

    monkeypatch.setattr(host_service_cli, "run_reserved", fake_run_reserved)
    return seen


class FakeManager:
    def __init__(self):
        self.calls: list[tuple] = []

    def install(self, *, version=None, commit=None):
        self.calls.append(("install", version, commit))
        return {"action": "install", "role": "live", "version": version or "v1.2.3"}

    def update(self, *, version=None, commit=None):
        self.calls.append(("update", version, commit))
        return {"action": "update", "role": "live", "version": version or "v1.3.0"}

    def rollback(self):
        self.calls.append(("rollback",))
        return {"action": "rollback", "role": "live"}

    def cutover(self, *, version=None, commit=None, undo=False):
        self.calls.append(("cutover", version, commit, undo))
        return {"action": "cutover-undo" if undo else "cutover", "role": "live"}

    def status(self):
        self.calls.append(("status",))
        return {"role": "live", "installed": False}


def test_help_lists_all_subcommands_and_role_choices(capsys):
    with pytest.raises(SystemExit) as caught:
        host_service_cli.main(["--help"])
    assert caught.value.code == 0
    text = capsys.readouterr().out
    for marker in ("install", "update", "rollback", "status", "cutover"):
        assert marker in text
    for command in ("install", "update", "rollback", "status", "cutover"):
        with pytest.raises(SystemExit) as sub:
            host_service_cli.main([command, "--help"])
        assert sub.value.code == 0
        sub_help = capsys.readouterr().out
        assert "--role" in sub_help and "live" in sub_help and "staging" in sub_help


def test_install_and_cutover_help_list_release_options(capsys):
    for command in ("install", "cutover"):
        with pytest.raises(SystemExit) as caught:
            host_service_cli.main([command, "--help"])
        assert caught.value.code == 0
        text = capsys.readouterr().out
        assert "--role" in text and "--version" in text and "--commit" in text
        if command == "cutover":
            assert "--undo" in text


@pytest.mark.parametrize(
    "argv",
    [
        ["install"],
        ["install", "--role", "production"],
        ["install", "--role", "live", "--version", "v1.0.0", "--commit", "a" * 40],
        ["status", "--version", "v1.0.0"],
        ["cutover", "--role", "live", "--undo", "--version", "v1.0.0"],
        ["cutover", "--role", "live", "--version", "v1.0.0", "--commit", "a" * 40],
        ["unknown"],
    ],
)
def test_invalid_cli_usage_exits_2(argv):
    with pytest.raises(SystemExit) as caught:
        host_service_cli.main(argv)
    assert caught.value.code == 2


def test_cli_dispatches_install_update_rollback_cutover_status_and_prints_json(monkeypatch, capsys, reserved):
    manager = FakeManager()
    monkeypatch.setattr(host_service_cli, "_build_manager", lambda _args: manager)

    assert host_service_cli.main(["install", "--role", "live", "--version", "v1.0.0"]) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "install"
    assert host_service_cli.main(["update", "--role", "live", "--commit", "b" * 40]) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "update"
    assert host_service_cli.main(["rollback", "--role", "live"]) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "rollback"
    assert host_service_cli.main(["cutover", "--role", "staging", "--version", "v2.0.0"]) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "cutover"
    assert host_service_cli.main(["cutover", "--role", "staging", "--undo"]) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "cutover-undo"
    assert host_service_cli.main(["status", "--role", "staging"]) == 0
    assert json.loads(capsys.readouterr().out)["installed"] is False
    assert manager.calls == [
        ("install", "v1.0.0", None),
        ("update", None, "b" * 40),
        ("rollback",),
        ("cutover", "v2.0.0", None, False),
        ("cutover", None, None, True),
        ("status",),
    ]
    assert [item[:2] for item in reserved] == [
        ("live", "Factory Backend host-service install"),
        ("live", "Factory Backend host-service update"),
        ("live", "Factory Backend host-service rollback"),
        ("staging", "Factory Backend host-service cutover"),
        ("staging", "Factory Backend host-service undo"),
    ]


def test_cli_reports_failures_as_exit_1_without_traceback(monkeypatch, capsys, reserved):
    class Failing:
        def install(self, **_kwargs):
            raise HostServiceError("release verification failed")

    monkeypatch.setattr(host_service_cli, "_build_manager", lambda _args: Failing())
    assert host_service_cli.main(["install", "--role", "live"]) == 1
    captured = capsys.readouterr()
    assert "Host service install failed: release verification failed" in captured.err
    assert captured.out == ""


def test_build_manager_requires_vps_ssh_config_and_uses_role(monkeypatch, tmp_path):
    seen = {}

    class FakeTransport:
        def __init__(self, config):
            seen["config"] = config

    class FakeManager:
        def __init__(self, **kwargs):
            seen.update(kwargs)

    monkeypatch.setattr(host_service_cli, "resolve_factory_root", lambda: tmp_path)
    monkeypatch.setattr("sandbox.infra_deploy.resolve_vps_ssh_config", lambda **kwargs: SimpleNamespace(host="h"))
    monkeypatch.setattr("sandbox.host_service._transport.SshHost", FakeTransport)
    monkeypatch.setattr("sandbox.host_service._installer.HostServiceManager", FakeManager)
    (tmp_path / ".env").write_text("APPS_BASE_DOMAIN=apps.example.com\n")
    args = SimpleNamespace(command="status", role="staging")
    host_service_cli._build_manager(args)
    assert seen["role"] == "staging"
    assert seen["config"].host == "h"
    assert seen["env_map"]["APPS_BASE_DOMAIN"] == "apps.example.com"
    assert seen["layout"].root == "/opt/factory-backend"


def test_sandbox_main_dispatches_host_service_subcommand(monkeypatch):
    seen = []

    def fake_main(argv):
        seen.append(list(argv))
        return 7

    monkeypatch.setattr("sandbox.host_service._cli.main", fake_main)
    monkeypatch.setattr(sys, "argv", ["modal-sandbox", "host-service", "status", "--role", "live"])
    with pytest.raises(SystemExit) as caught:
        sandbox_main.main()
    assert caught.value.code == 7
    assert seen == [["status", "--role", "live"]]


def test_top_level_modal_sandbox_help_mentions_host_service():
    from sandbox.cli import create_parser

    text = create_parser().format_help()
    assert "modal-sandbox host-service <install|update|rollback|status|cutover>" in text
