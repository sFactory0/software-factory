"""The Vercel CLI source upload for the dashboards (ADR 0203)."""

from __future__ import annotations

import io
import json
import os
import subprocess
import tarfile
from pathlib import Path

import httpx
import pytest

from sandbox.vercel import _source as source_module
from sandbox.vercel._errors import VercelError, VercelPreCliError
from sandbox.vercel._source import (
    SourceDeployment,
    VercelCliSource,
    export_commit,
    export_github_commit,
)

pytestmark = pytest.mark.slow_sandbox

TOKEN = "vercel-secret-token"
PROJECT = "prj-dashboard"


def _git(repository: Path, *arguments: str, env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *arguments],
        cwd=repository,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.fixture
def git_env(tmp_path) -> dict[str, str]:
    """A controlled Git environment, so operator configuration cannot change the result."""
    return {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path),
        "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.test",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.test",
    }


@pytest.fixture
def repository(tmp_path, git_env) -> tuple[Path, str]:
    """A real repository with one committed file."""
    root = tmp_path / "repository"
    root.mkdir()
    _git(root, "init", "--quiet", "-b", "main", env=git_env)
    (root / "tracked.txt").write_text("tracked\n", encoding="utf-8")
    _git(root, "add", "tracked.txt", env=git_env)
    _git(root, "commit", "--quiet", "-m", "initial", env=git_env)
    commit = _git(root, "rev-parse", "HEAD", env=git_env).stdout.strip()
    return root, commit


class FakeRunner:
    """The Vercel CLI process, scripted; it records argv, environment, and the source tree."""

    def __init__(self, *, payload: dict | None = None, returncode: int = 0, stderr: str = ""):
        self.payload = payload
        self.returncode = returncode
        self.stderr = stderr
        self.calls: list[dict] = []
        self.trees: list[list[str]] = []

    def __call__(self, command, **options):
        self.trees.append(sorted(path.name for path in Path(options["cwd"]).iterdir()))
        self.calls.append({"command": command, **options})
        stdout = "" if self.payload is None else json.dumps(self.payload)
        return subprocess.CompletedProcess(command, self.returncode, stdout=stdout, stderr=self.stderr)


def _flag_value(command: list[str], flag: str) -> str:
    return command[command.index(flag) + 1]


def _source(repository, monkeypatch, runner, *, scope=None, environment=None) -> VercelCliSource:
    root, _ = repository
    monkeypatch.setenv("VERCEL_CLI", "vercel")
    return VercelCliSource(
        root,
        TOKEN,
        scope=scope,
        runner=runner,
        environment=environment if environment is not None else {"HOME": str(root.parent)},
    )


def test_export_commit_contains_the_tracked_files_and_excludes_untracked_state(tmp_path, repository, git_env):
    root, commit = repository
    (root / ".env").write_text("WEB_UI_PASSWORD=do-not-upload\n", encoding="utf-8")
    build = root / "dashboard" / "apps" / "web" / ".next"
    build.mkdir(parents=True)
    (build / "cache.bin").write_bytes(b"local build output")
    (root / "untracked.txt").write_text("local change\n", encoding="utf-8")
    assert _git(root, "status", "--porcelain", env=git_env).stdout.splitlines()

    destination = tmp_path / "export"
    export_commit(root, commit, destination)

    assert (destination / "tracked.txt").read_text(encoding="utf-8") == "tracked\n"
    assert not (destination / ".env").exists()
    assert not (destination / "untracked.txt").exists()
    assert not (destination / "dashboard").exists()
    assert not (destination / ".git").exists()


def test_export_commit_rejects_a_commit_missing_from_the_checkout(tmp_path, repository):
    root, _commit = repository
    destination = tmp_path / "export"

    with pytest.raises(VercelError) as error:
        export_commit(root, "f" * 40, destination)

    assert error.value.status == 404
    assert "not available" in str(error.value)


def test_export_commit_requires_a_full_commit(tmp_path, repository):
    root, _commit = repository

    with pytest.raises(VercelError) as error:
        export_commit(root, "abc1234", tmp_path / "export")

    assert error.value.status == 400


def test_export_commit_refuses_a_destination_that_already_has_files(tmp_path, repository):
    root, commit = repository
    destination = tmp_path / "export"
    destination.mkdir()
    (destination / "stale.txt").write_text("stale\n", encoding="utf-8")

    with pytest.raises(VercelError) as error:
        export_commit(root, commit, destination)

    assert error.value.status == 500
    assert (destination / "stale.txt").read_text(encoding="utf-8") == "stale\n"
    assert not (destination / "tracked.txt").exists()


def _tarball(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(f"factory-org-software-factory-abc123/{name}")
            info.size = len(data)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def test_github_commit_export_strips_the_root_and_authorizes(tmp_path):
    seen = []
    archive = _tarball({"tracked.txt": b"tracked\n", "dashboard/vercel.json": b"{}\n"})

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.headers.get("authorization")))
        return httpx.Response(200, content=archive)

    destination = tmp_path / "export"
    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
        export_github_commit(
            "a" * 40, destination, token="gh-token", org="factory-org", http_client=client,
        )

    assert seen == [(
        "GET",
        f"https://api.github.com/repos/factory-org/software-factory/tarball/{'a' * 40}",
        "Bearer gh-token",
    )]
    assert (destination / "tracked.txt").read_text(encoding="utf-8") == "tracked\n"
    assert (destination / "dashboard" / "vercel.json").read_text(encoding="utf-8") == "{}\n"
    assert [path.name for path in destination.iterdir() if path.name.startswith("factory-org")] == []


def test_github_commit_export_refuses_a_missing_commit(tmp_path):
    transport = httpx.MockTransport(lambda request: httpx.Response(404, json={"message": "Not Found"}))
    with httpx.Client(transport=transport) as client:
        with pytest.raises(VercelError) as error:
            export_github_commit(
                "f" * 40, tmp_path / "export", token="gh-token", org="factory-org", http_client=client,
            )
    assert error.value.status == 404
    assert "not available" in str(error.value)


def test_cli_source_upload_accepts_an_export_hook(repository, monkeypatch):
    _, commit = repository
    runner = FakeRunner(payload={"id": "dpl_3", "url": "dpl-3.vercel.app", "readyState": "QUEUED"})
    monkeypatch.setenv("VERCEL_CLI", "vercel")

    def export_hook(source_commit, destination):
        (destination / "exported.txt").write_text(source_commit, encoding="utf-8")

    source = VercelCliSource(
        repository[0], TOKEN, runner=runner, environment={"HOME": str(repository[0].parent)},
        exporter=export_hook,
    )
    deployed = source.deploy(commit, PROJECT)

    assert deployed.id == "dpl_3"
    assert runner.trees == [["exported.txt"]]


@pytest.mark.parametrize("scope", ["team-1", None])
def test_cli_source_upload_uses_the_release_flags_and_keeps_the_token_in_the_environment(
    repository, monkeypatch, scope
):
    _, commit = repository
    runner = FakeRunner(payload={
        "status": "ok",
        "deployment": {"id": "dpl_1", "url": "dpl-1.vercel.app", "readyState": "READY"},
    })
    source = _source(repository, monkeypatch, runner, scope=scope)

    deployed = source.deploy(commit, PROJECT)

    call = runner.calls[0]
    command = call["command"]
    assert command[:2] == ["vercel", "deploy"]
    for flag in ("--prod", "--yes", "--no-wait", "--json"):
        assert flag in command
    assert _flag_value(command, "--project") == PROJECT
    assert _flag_value(command, "--build-env") == f"NEXT_PUBLIC_DASHBOARD_COMMIT={commit}"
    assert _flag_value(command, "--meta") == f"factoryCommit={commit}"
    if scope is not None:
        assert _flag_value(command, "--scope") == scope
    else:
        assert "--scope" not in command

    assert all(TOKEN not in argument for argument in command)
    environment = call["env"]
    assert environment["VERCEL_TOKEN"] == TOKEN
    assert environment["CI"] == "1"
    assert [key for key, value in environment.items() if TOKEN in value] == ["VERCEL_TOKEN"]
    assert runner.trees == [["tracked.txt"]]
    assert deployed == SourceDeployment(id="dpl_1", url="https://dpl-1.vercel.app", state="READY")


def test_cli_source_upload_parses_a_flat_deployment_object(repository, monkeypatch):
    _, commit = repository
    runner = FakeRunner(payload={
        "id": "dpl_2", "url": "https://dpl-2.vercel.app", "readyState": "QUEUED",
    })
    source = _source(repository, monkeypatch, runner)

    deployed = source.deploy(commit, PROJECT)

    assert deployed == SourceDeployment(id="dpl_2", url="https://dpl-2.vercel.app", state="QUEUED")


def test_cli_source_upload_marks_a_missing_cli_as_pre_cli(repository, monkeypatch):
    _, commit = repository
    runner = FakeRunner(payload={"id": "dpl_1"})
    monkeypatch.delenv("VERCEL_CLI", raising=False)
    monkeypatch.setattr(source_module.shutil, "which", lambda name: None)
    source = VercelCliSource(
        repository[0], TOKEN, runner=runner, environment={"HOME": str(repository[0].parent)},
    )

    with pytest.raises(VercelPreCliError) as error:
        source.deploy(commit, PROJECT)

    assert error.value.status == 503
    assert "Vercel CLI is not installed" in str(error.value)
    assert runner.calls == []


def test_cli_source_upload_marks_a_cli_launch_failure_as_pre_cli(repository, monkeypatch):
    _, commit = repository
    monkeypatch.setenv("VERCEL_CLI", "vercel")

    def missing_runner(command, **options):
        raise FileNotFoundError("No such file or directory: 'vercel'")

    source = VercelCliSource(
        repository[0], TOKEN, runner=missing_runner,
        environment={"HOME": str(repository[0].parent)},
    )

    with pytest.raises(VercelPreCliError) as error:
        source.deploy(commit, PROJECT)

    assert error.value.status == 503
    assert "could not start" in str(error.value)
    assert TOKEN not in str(error.value)


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (VercelError("No source archive for the commit was uploaded.", status=409), 409),
        (RuntimeError("source export failed"), 502),
    ],
)
def test_cli_source_upload_marks_an_exporter_failure_as_pre_cli(repository, monkeypatch, failure, status):
    _, commit = repository
    runner = FakeRunner(payload={"id": "dpl_1"})
    monkeypatch.setenv("VERCEL_CLI", "vercel")

    def failing_exporter(source_commit, destination):
        raise failure

    source = VercelCliSource(
        repository[0], TOKEN, runner=runner, environment={"HOME": str(repository[0].parent)},
        exporter=failing_exporter,
    )

    with pytest.raises(VercelPreCliError) as error:
        source.deploy(commit, PROJECT)

    assert error.value.status == status
    assert str(failure) in str(error.value)
    assert runner.calls == []


def test_cli_source_upload_redacts_the_token_from_a_failed_command(repository, monkeypatch):
    _, commit = repository
    runner = FakeRunner(returncode=1, stderr=f"Error: invalid token {TOKEN}\n")
    source = _source(repository, monkeypatch, runner)

    with pytest.raises(VercelError) as error:
        source.deploy(commit, PROJECT)

    message = str(error.value)
    assert "The Vercel CLI could not deploy the dashboard." in message
    assert "<redacted>" in message
    assert TOKEN not in message
    assert not isinstance(error.value, VercelPreCliError)


def test_cli_source_upload_reports_a_timeout_as_an_uncertain_outcome(repository, monkeypatch):
    _, commit = repository

    def timeout_runner(command, **options):
        raise subprocess.TimeoutExpired(command, options["timeout"])

    monkeypatch.setenv("VERCEL_CLI", "vercel")
    source = VercelCliSource(
        repository[0], TOKEN, runner=timeout_runner,
        environment={"HOME": str(repository[0].parent)},
    )

    with pytest.raises(VercelError) as error:
        source.deploy(commit, PROJECT)

    assert error.value.status == 504
    assert "uncertain" in str(error.value)
    assert TOKEN not in str(error.value)
    assert not isinstance(error.value, VercelPreCliError)


def test_cli_source_upload_redacts_the_token_from_a_json_error(repository, monkeypatch):
    _, commit = repository
    runner = FakeRunner(payload={"status": "error", "message": f"invalid token {TOKEN}"})
    source = _source(repository, monkeypatch, runner)

    with pytest.raises(VercelError) as error:
        source.deploy(commit, PROJECT)

    message = str(error.value)
    assert "<redacted>" in message
    assert TOKEN not in message
