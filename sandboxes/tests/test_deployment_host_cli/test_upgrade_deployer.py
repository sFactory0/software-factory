"""The Deployment Backend upgrade submits the Deployment Dashboard and records its input marker (ADR 0215)."""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
import json
import subprocess

import httpx
import pytest

from sandbox.deployment_cli import _infra
from sandbox.deployments import _ghcr

COMMIT = "a" * 40
MARKER = "e" * 64
RELEASE_MARK = "dashboards_vercel_cli --deploy --kind deployer"


def _status(**data) -> str:
    """The JSON that `dashboards --deploy --kind deployer` prints once the deployer submission is recorded."""
    record = {
        "commit": COMMIT,
        "target_kinds": ["deployer"],
        "submitted_at": "2026-12-23T10:00:00Z",
        "deployments": {"deployer": {"id": "dpl_deployer", "url": "https://deploy.example.test"}},
        "input_fingerprints": {"deployer": MARKER},
    }
    record.update(data)
    return json.dumps({"available": True, "data": record}, indent=2, sort_keys=True)


@pytest.fixture
def host(tmp_path, monkeypatch):
    """Replaces every SSH, Docker, and provider call of the upgrade with a recorder."""
    monkeypatch.setenv("GH_ORG_NAME", "example-org")
    # A synthetic registry token satisfies the no-token refusal (issue #905); tests that need none remove it.
    monkeypatch.delenv("GHCR_TOKEN", raising=False)
    monkeypatch.setenv("GH_TOKEN", "ghp_synthetic_token")
    monkeypatch.delenv("FACTORY_DEPLOYMENT_CHANNEL", raising=False)
    monkeypatch.delenv("FACTORY_BACKEND_CONTAINER_NAME", raising=False)
    calls: list[str] = []
    state = {"release_code": 0, "release_stdout": _status(), "release_stderr": "",
             "marker_calls": 0, "marker": {"deployer": MARKER}}

    def fake_run(args, **_kwargs):
        calls.append(args)
        if RELEASE_MARK in args:
            return subprocess.CompletedProcess(args, state["release_code"], state["release_stdout"], state["release_stderr"])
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


def test_upgrade_renders_the_staging_pair_from_the_root_environment(host, monkeypatch):
    rendered: list[dict] = []
    root_env = {"STAGING_WEB_UI_USERNAME": "factory-preview", "STAGING_WEB_UI_PASSWORD": "preview-secret"}
    monkeypatch.setattr(_infra, "parse_env_file", lambda _path: root_env)

    def record(credentials, *_args):
        rendered.append(credentials)
        return "WEB_UI_USERNAME=admin\n"

    monkeypatch.setattr(_infra, "_render_host_env", record)
    assert _upgrade() == 0
    assert rendered[0]["STAGING_WEB_UI_USERNAME"] == "factory-preview"
    assert rendered[0]["STAGING_WEB_UI_PASSWORD"] == "preview-secret"


def test_deploy_action_leaves_the_deployer_alone(host):
    assert _upgrade(action="deploy") == 0

    assert host.state["marker_calls"] == 0
    assert not any(RELEASE_MARK in call for call in host.calls)


def test_a_failed_deployer_release_is_reported_after_the_backend_was_replaced(host, capsys):
    host.state["release_code"] = 1
    host.state["release_stdout"] = ""
    host.state["release_stderr"] = "Vercel is not connected."

    assert _upgrade() == 1

    assert any("up -d" in call for call in host.calls)
    err = capsys.readouterr().err
    assert "the Deployment Backend was upgraded" in err
    assert "Vercel is not connected." in err


@pytest.mark.parametrize("token_name", ["GH_TOKEN", "GHCR_TOKEN"])
def test_either_registry_token_lets_the_upgrade_verify_the_images(host, monkeypatch, token_name):
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setenv(token_name, "ghp_synthetic_token")

    assert _upgrade() == 0


def test_upgrade_refuses_before_any_ssh_step_without_a_registry_token(host, monkeypatch, capsys):
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GHCR_TOKEN", raising=False)

    assert _upgrade() == 1

    assert host.calls == []
    assert host.state["marker_calls"] == 0
    err = capsys.readouterr().err
    assert "Deployment Backend installation failed: GHCR_TOKEN and GH_TOKEN are both unset" in err
    assert "Factory Settings → Deployment → Deploy Core Deployment Stack" in err
    assert "Factory Host" in err
    assert "Traceback" not in err


@pytest.mark.parametrize("status", [401, 403])
def test_a_ghcr_refusal_is_printed_by_name_and_stops_before_the_backend_is_replaced(host, monkeypatch, capsys, status):
    def refused(*args, **kwargs):
        with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(status))) as client:
            return _ghcr.ensure_stack_images(*args, http_client=client, **kwargs)

    monkeypatch.setattr(_infra, "ensure_stack_images", refused)

    assert _upgrade() == 1

    assert not any("up -d" in call for call in host.calls)
    err = capsys.readouterr().err
    assert f"GHCR refused access to example-org/software-factory-deployment-backend-api (HTTP {status})" in err
    assert "the GitHub token from GHCR_TOKEN or GH_TOKEN was rejected" in err
    assert "Factory Settings → Deployment → Deploy Core Deployment Stack" in err
    assert "ghp_synthetic_token" not in err
    assert "Traceback" not in err


def _stub_release(monkeypatch, *, stdout="", returncode=0, stderr="", timed_out=False):
    """Replaces the SSH-wrapped `docker exec` of `_release_deployer` with one fixed outcome."""
    def fake_run(args, **kwargs):
        if timed_out:
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        return subprocess.CompletedProcess(args, returncode, stdout, stderr)

    monkeypatch.setattr(_infra.subprocess, "run", fake_run)
    monkeypatch.setattr(_infra, "build_ssh_cmd", lambda _config, command: command)


def _release():
    return _infra._release_deployer(None, {}, COMMIT, MARKER)


UNRECORDED_STDOUT = [
    pytest.param("", id="empty-stdout"),
    pytest.param("Vercel is not connected.", id="plain-text"),
    pytest.param("[]", id="json-not-an-object"),
    pytest.param(json.dumps({"available": False, "data": None}), id="no-saved-release"),
    pytest.param(_status(target_kinds=["dashboard"]), id="dashboard-only-submission"),
    pytest.param(_status(commit="b" * 40), id="saved-release-for-another-commit"),
    pytest.param(_status(submitted_at=""), id="no-submission-time"),
    pytest.param(_status(deployments={}), id="no-deployment-recorded"),
    pytest.param(_status(deployments={"deployer": {"id": ""}}), id="deployment-without-id"),
    pytest.param(_status(input_fingerprints={}), id="input-marker-not-saved"),
    pytest.param(_status(input_fingerprints={"deployer": "f" * 64}), id="different-input-marker"),
]


@pytest.mark.parametrize("stdout", UNRECORDED_STDOUT)
def test_release_refuses_unless_the_saved_release_records_the_deployer_submission(monkeypatch, capsys, stdout):
    _stub_release(monkeypatch, stdout=stdout)

    with pytest.raises(RuntimeError) as error:
        _release()

    assert "submission was not recorded" in str(error.value)
    assert "the Deployment Backend was already upgraded" in str(error.value)
    assert "submitted at" not in capsys.readouterr().out


def test_release_prints_the_success_line_only_for_a_recorded_submission(monkeypatch, capsys):
    _stub_release(monkeypatch, stdout=_status())

    _release()

    assert (f"Vercel Deployment Dashboard submitted at {COMMIT[:12]} with its input marker recorded"
            in capsys.readouterr().out)


def test_release_reports_a_timeout_after_the_backend_was_replaced(monkeypatch):
    _stub_release(monkeypatch, timed_out=True)

    with pytest.raises(RuntimeError, match="timed out; the Deployment Backend was upgraded"):
        _release()


def test_release_reports_a_nonzero_exit_with_its_output(monkeypatch):
    _stub_release(monkeypatch, returncode=1, stderr="Vercel is not connected.")

    with pytest.raises(RuntimeError, match="failed; the Deployment Backend was upgraded. Vercel is not connected."):
        _release()
