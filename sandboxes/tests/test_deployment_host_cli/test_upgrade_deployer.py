"""The Deployment Backend upgrade submits the Deployment Dashboard and records its input marker (ADR 0215)."""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
import subprocess

import pytest

from sandbox.deployment_cli import _infra

COMMIT = "a" * 40
MARKER = "e" * 64
RELEASE_MARK = "dashboards_vercel_cli --deploy --kind deployer"


@pytest.fixture
def host(tmp_path, monkeypatch):
    """Replaces every SSH, Docker, and provider call of the upgrade with a recorder."""
    monkeypatch.setenv("GH_ORG_NAME", "example-org")
    monkeypatch.delenv("FACTORY_DEPLOYMENT_CHANNEL", raising=False)
    monkeypatch.delenv("FACTORY_BACKEND_CONTAINER_NAME", raising=False)
    calls: list[str] = []
    state = {"release_code": 0, "release_stderr": "", "marker_calls": 0, "marker": {"deployer": MARKER}}

    def fake_run(args, **_kwargs):
        calls.append(args)
        if RELEASE_MARK in args:
            return subprocess.CompletedProcess(args, state["release_code"], "", state["release_stderr"])
        return subprocess.CompletedProcess(args, 0, "", "")

    def fake_markers(root, env, commit):
        state["marker_calls"] += 1
        assert commit == COMMIT
        return state["marker"]

    @contextmanager
    def no_reservation(*_args, **_kwargs):
        yield

    monkeypatch.setattr(_infra.subprocess, "run", fake_run)
    monkeypatch.setattr(_infra, "resolve_factory_root", lambda: tmp_path)
    monkeypatch.setattr(_infra, "parse_env_file", lambda _path: {})
    monkeypatch.setattr(_infra, "resolve_vps_ssh_config", lambda **_kwargs: SimpleNamespace(host="factory"))
    monkeypatch.setattr(_infra, "build_ssh_cmd", lambda _config, command: command)
    monkeypatch.setattr(_infra, "stream_source_archive", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(_infra, "ensure_stack_images", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(_infra, "_registry_login", lambda *_args: None)
    monkeypatch.setattr(_infra, "resolve_web_ui_credentials", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(_infra, "_render_host_env", lambda *_args: "WEB_UI_USERNAME=admin\n")
    monkeypatch.setattr(_infra, "reserve_scope", no_reservation)
    monkeypatch.setattr("sandbox.dashboards_vercel_cli._input_fingerprints", fake_markers)
    return SimpleNamespace(calls=calls, state=state)


def _upgrade(action="upgrade"):
    return _infra.main([action, "--host", "factory.example", "--commit", COMMIT])


def _index(calls, needle):
    return next(index for index, call in enumerate(calls) if needle in call)


def test_upgrade_replaces_the_backend_then_submits_the_deployer_with_its_marker(host, capsys):
    assert _upgrade() == 0

    replaced = _index(host.calls, "up -d --remove-orphans")
    released = _index(host.calls, RELEASE_MARK)
    assert replaced < released
    assert host.calls[released] == (
        "docker exec factory-backend python -m sandbox.dashboards_vercel_cli --deploy --kind deployer "
        f"--commit {COMMIT} --input-fingerprint {MARKER}"
    )
    assert "Run `modal-sandbox infra dashboards --refresh`" in capsys.readouterr().out


def test_upgrade_refuses_before_replacing_the_backend_when_the_marker_is_unknown(host, capsys):
    host.state["marker"] = {}

    assert _upgrade() == 1

    assert not any("up -d" in call for call in host.calls)
    assert "the Deployment Backend was not changed" in capsys.readouterr().err


def test_deploy_action_leaves_the_deployer_alone(host):
    assert _upgrade(action="deploy") == 0

    assert host.state["marker_calls"] == 0
    assert not any(RELEASE_MARK in call for call in host.calls)


def test_a_failed_deployer_release_is_reported_after_the_backend_was_replaced(host, capsys):
    host.state["release_code"] = 1
    host.state["release_stderr"] = "Vercel is not connected."

    assert _upgrade() == 1

    assert any("up -d" in call for call in host.calls)
    err = capsys.readouterr().err
    assert "the Deployment Backend was upgraded" in err
    assert "Vercel is not connected." in err
