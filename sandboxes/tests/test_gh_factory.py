"""`gh` exchanges the launch capability for a GH_TOKEN that only its child process receives (ADR 0202, ADR 0219)."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from shared.yaml_loader import load_yaml_file

pytestmark = pytest.mark.slow_sandbox

SHARED = Path(__file__).resolve().parents[1] / "shared"
TOKEN_URL = "https://factory.example.com/api/device-access/github-token"
LAUNCH_ENV = ("GH_TOKEN", "GITHUB_TOKEN", "FACTORY_GITHUB_TOKEN_URL", "FACTORY_GITHUB_CAPABILITY")


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SHARED / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _token_response(token: str = "ghs_scoped") -> _Response:
    return _Response(json.dumps({"token": token, "expires_at": "2026-12-18T07:00:00Z"}).encode("utf-8"))


@pytest.fixture
def gh(monkeypatch):
    """The gh wrapper with `os.execve` captured: (module, launches) where launches records each exec."""
    for name in LAUNCH_ENV:
        monkeypatch.delenv(name, raising=False)
    launches: list[tuple[str, list[str], dict[str, str]]] = []
    monkeypatch.setattr(os, "execve", lambda path, argv, env: launches.append((path, argv, env)))
    return _load("factory_gh", "factory_gh.py"), launches


def test_without_a_capability_gh_runs_the_real_binary_unchanged(gh):
    module, launches = gh
    assert module.main(["gh", "pr", "list"]) == 0
    path, argv, env = launches[0]
    assert (path, argv) == ("/usr/bin/gh", ["gh", "pr", "list"])
    assert "GH_TOKEN" not in env
    assert "GH_TOKEN" not in os.environ


def test_a_capability_becomes_a_gh_token_only_in_the_child_environment(gh, monkeypatch):
    module, launches = gh
    monkeypatch.setenv("FACTORY_GITHUB_TOKEN_URL", TOKEN_URL)
    monkeypatch.setenv("FACTORY_GITHUB_CAPABILITY", "cred.secret")
    with patch("urllib.request.urlopen", return_value=_token_response()) as opened:
        assert module.main(["gh", "api", "repos/example-org/app"]) == 0
    opened.assert_called_once()
    _, argv, env = launches[0]
    assert argv == ["gh", "api", "repos/example-org/app"]
    assert env["GH_TOKEN"] == "ghs_scoped"
    # The child needs no capability of its own, and the wrapper process keeps no token.
    assert "FACTORY_GITHUB_CAPABILITY" not in env and "FACTORY_GITHUB_TOKEN_URL" not in env
    assert "GH_TOKEN" not in os.environ


def test_a_failed_exchange_stops_gh_instead_of_running_it_unauthenticated(gh, monkeypatch, capsys):
    module, launches = gh
    monkeypatch.setenv("FACTORY_GITHUB_TOKEN_URL", TOKEN_URL)
    monkeypatch.setenv("FACTORY_GITHUB_CAPABILITY", "cred.super-secret")
    with patch("urllib.request.urlopen", side_effect=OSError("offline")):
        assert module.main(["gh", "pr", "list"]) == 1
    assert launches == []
    captured = capsys.readouterr()
    assert "Factory could not issue GitHub access" in captured.err
    assert "super-secret" not in captured.err + captured.out


def test_a_revoked_capability_stops_gh_with_a_safe_message(gh, monkeypatch, capsys):
    import urllib.error

    module, launches = gh
    monkeypatch.setenv("FACTORY_GITHUB_TOKEN_URL", TOKEN_URL)
    monkeypatch.setenv("FACTORY_GITHUB_CAPABILITY", "cred.revoked-secret")
    rejected = urllib.error.HTTPError(TOKEN_URL, 401, "Unauthorized", None, None)
    with patch("urllib.request.urlopen", side_effect=rejected):
        assert module.main(["gh", "pr", "create", "--fill"]) == 1
    assert launches == []
    captured = capsys.readouterr()
    assert "Factory could not issue GitHub access" in captured.err
    assert "revoked-secret" not in captured.err + captured.out


def test_a_permission_failure_detail_reaches_gh_without_leaking_secrets(gh, monkeypatch, capsys):
    import urllib.error

    module, launches = gh
    monkeypatch.setenv("FACTORY_GITHUB_TOKEN_URL", TOKEN_URL)
    monkeypatch.setenv("FACTORY_GITHUB_CAPABILITY", "cred.secret")
    detail = (
        "The GitHub App installation is missing required permissions: Actions (write). "
        "Update the App installation on GitHub, then verify or reconnect the GitHub Organization "
        "Connection in Factory Settings → Connections."
    )
    rejected = urllib.error.HTTPError(
        TOKEN_URL, 409, "Conflict", None, io.BytesIO(json.dumps({"detail": detail}).encode("utf-8"))
    )
    with patch("urllib.request.urlopen", side_effect=rejected):
        assert module.main(["gh", "api", "repos/example-org/app"]) == 1
    assert launches == []
    captured = capsys.readouterr()
    assert "Actions (write)" in captured.err and "verify or reconnect" in captured.err
    assert "cred.secret" not in captured.err + captured.out


def test_each_invocation_exchanges_the_capability_for_a_fresh_token(gh, monkeypatch):
    module, launches = gh
    monkeypatch.setenv("FACTORY_GITHUB_TOKEN_URL", TOKEN_URL)
    monkeypatch.setenv("FACTORY_GITHUB_CAPABILITY", "cred.secret")
    with patch("urllib.request.urlopen", side_effect=[_token_response("ghs_first"), _token_response("ghs_second")]) as opened:
        assert module.main(["gh", "pr", "list"]) == 0
        assert module.main(["gh", "issue", "list"]) == 0
    assert opened.call_count == 2
    assert [launch[2]["GH_TOKEN"] for launch in launches] == ["ghs_first", "ghs_second"]


@pytest.mark.parametrize(
    "variables",
    [
        {"FACTORY_GITHUB_TOKEN_URL": TOKEN_URL},
        {"FACTORY_GITHUB_TOKEN_URL": "http://insecure.example/token", "FACTORY_GITHUB_CAPABILITY": "cred.secret"},
    ],
)
def test_a_partial_or_insecure_configuration_fails_closed(gh, monkeypatch, capsys, variables):
    module, launches = gh
    for name, value in variables.items():
        monkeypatch.setenv(name, value)
    assert module.main(["gh", "auth", "status"]) == 1
    assert launches == []
    assert "configured incorrectly" in capsys.readouterr().err


def test_the_shared_exchange_posts_only_the_capability_and_returns_the_token(monkeypatch):
    shared = _load("factory_github_access", "factory_github_access.py")
    sent: dict[str, object] = {}

    def fake_urlopen(request, timeout=None):
        sent["url"] = request.full_url
        sent["body"] = json.loads(request.data.decode("utf-8"))
        return _token_response("ghs_one")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    assert shared.issue_token(TOKEN_URL, "cred.secret") == "ghs_one"
    assert sent == {"url": TOKEN_URL, "body": {"credential": "cred.secret"}}


def test_the_wrapper_runs_a_real_binary_with_the_same_arguments(tmp_path):
    fake = tmp_path / "real-gh"
    fake.write_text('#!/bin/sh\necho "args=$*"\necho "token=${GH_TOKEN:-unset}"\n', encoding="utf-8")
    fake.chmod(0o755)
    runner = tmp_path / "run_wrapper.py"
    runner.write_text(
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('factory_gh', {str(SHARED / 'factory_gh.py')!r})\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        f"module.REAL_GH = {str(fake)!r}\n"
        "sys.exit(module.main(['gh', 'issue', 'view', '12']))\n",
        encoding="utf-8",
    )
    env = {key: value for key, value in os.environ.items() if key not in LAUNCH_ENV}
    result = subprocess.run(
        [sys.executable, str(runner)], env=env, capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "args=issue view 12\ntoken=unset\n"


def test_the_image_installs_the_wrapper_as_gh_and_the_exchange_beside_it():
    tools = []

    def walk(node):
        if isinstance(node, dict):
            if "install" in node and "source" in node:
                tools.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(load_yaml_file(SHARED / "image" / "manifest.yaml"))
    installs = {tool["install"]: tool["source"] for tool in tools}
    assert installs["/usr/local/bin/gh"] == "shared/factory_gh.py"
    assert installs["/usr/local/bin/factory_github_access.py"] == "shared/factory_github_access.py"
    assert installs["/usr/local/bin/git-credential-factory"] == "shared/git_credential_factory.py"


def test_the_image_pins_the_checksummed_official_gh_release_at_usr_bin_gh():
    from shared.image._manifest import manifest
    from shared.image._render import render_steps
    from shared.image._versions import GH_SHA256, GH_TAR_URL, VERSION_CONTEXT

    module = _load("factory_gh", "factory_gh.py")
    assert module.REAL_GH == "/usr/bin/gh"
    assert manifest.versions.gh_version == "2.97.0"
    assert manifest.versions.gh_sha256 == GH_SHA256 == (
        "a2c9b8497e1f85b1ad0dfcb78b5a622e098801b8e461e459e88e1ee12f018112"
    )
    assert GH_TAR_URL == (
        "https://github.com/cli/cli/releases/download/v2.97.0/gh_2.97.0_linux_amd64.tar.gz"
    )
    assert VERSION_CONTEXT["gh_version"] == "2.97.0"
    assert VERSION_CONTEXT["gh_tar_url"] == GH_TAR_URL
    assert "gh" not in manifest.base.apt
    commands = render_steps(manifest.base.install, VERSION_CONTEXT)
    download = next(i for i, command in enumerate(commands) if GH_TAR_URL in command and "curl -fsSL" in command)
    verify = next(
        i for i, command in enumerate(commands) if GH_SHA256 in command and "sha256sum -c -" in command
    )
    extract = next(
        i
        for i, command in enumerate(commands)
        if command.startswith("tar -xzf") and "/tmp/gh_2.97.0_linux_amd64.tar.gz" in command
    )
    install = next(i for i, command in enumerate(commands) if "/usr/bin/gh" in command)
    cleanup = next(
        i
        for i, command in enumerate(commands)
        if command.startswith("rm -rf") and "/tmp/gh_2.97.0_linux_amd64" in command
    )
    assert download < verify < extract < install < cleanup
    assert commands[install].startswith("install -D -m 0755")
    assert "gh_2.97.0_linux_amd64.tar.gz" in commands[cleanup]
