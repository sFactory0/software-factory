"""The Workstation Context viewer for a Docker Cloud sandbox: its backend choice and its running check (ADR 0190, ADR 0210)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi import HTTPException

from sandbox.docker import _access
from sandbox.docker._client import DockerExecResult
from sandbox.workstation import _inject
from sandbox.workstation import _installed_context as context
from sandbox.workstation._context import WorkstationContext



class StoppedClient:
    def __init__(self) -> None:
        self.commands: list = []

    def get_sandbox(self, uid: str) -> dict:
        return {"core": {"status": "stopped"}}

    def exec(self, uid: str, cmd, **kwargs) -> DockerExecResult:
        self.commands.append(list(cmd))
        return DockerExecResult(exit_code=0, stdout="{}", stderr="")


class NoRecords:
    def get_sandbox_features(self, sandbox_id: str):
        return None


@pytest.fixture
def docker_store(monkeypatch):
    monkeypatch.setattr("sandbox.apps._store.get_default_store", lambda: NoRecords())


class _Stream:
    def __init__(self, text: str):
        self._text = text

    def read(self) -> str:
        return self._text


class _Proc:
    def __init__(self, code: int, out: str = "", err: str = ""):
        self._code = code
        self.stdout = _Stream(out)
        self.stderr = _Stream(err)

    def wait(self) -> int:
        return self._code


class DockerLocalSandbox:
    """Runs the two read commands against a temporary Docker-like sandbox tree."""

    def __init__(self, home: Path, stored_json: Path):
        self.home = home
        self.stored_json = stored_json
        self.workdirs: list[str | None] = []

    def poll(self):
        return None

    def exec(self, *args, timeout=None, workdir=None):
        del timeout
        self.workdirs.append(workdir)
        if args[0] == "python3":
            done = subprocess.run([sys.executable, *args[1:]], capture_output=True, text=True, timeout=120, check=False)
            return _Proc(done.returncode, done.stdout, done.stderr)
        report = json.dumps({"schema": 1, "repository": {"target_dir": workdir}})
        return _Proc(0, report, "")


def test_a_running_docker_sandbox_reads_home_context_and_runs_check_sf_from_its_checkout(tmp_path, monkeypatch):
    home = tmp_path / "sandbox"
    stored_json = home / ".config/software-factory/workstation.json"
    stored_markdown = home / ".config/software-factory/workstation.md"
    claude = home / ".claude/CLAUDE.md"
    codex = home / ".codex/AGENTS.md"
    checkout = home / "software-factory"
    checkout.mkdir(parents=True)
    context_value = WorkstationContext(
        kind="docker-sandbox", backend="docker", isolation="container", sandbox_id="software-factory-abc123",
        repository="sFactory0/software-factory", manifest_version=1, manifest_digest="a00e241fa1a4355f",
        capabilities=("browser", "docker-cloud", "t3"),
        access={"factory_host": "available", "github": "repository-read-write"},
    )
    stored = _inject.context_files(context_value)
    stored_json.parent.mkdir(parents=True)
    stored_json.write_text(stored[_inject.CONTEXT_JSON_PATH], encoding="utf-8")
    stored_markdown.write_text(stored[_inject.CONTEXT_MARKDOWN_PATH], encoding="utf-8")
    for path in (claude, codex):
        path.parent.mkdir(parents=True)
        path.write_text("\n" + context_value.markdown(), encoding="utf-8")

    # Modal paths are absent; only the Docker layout holds the context.
    monkeypatch.setattr(context, "CONTEXT_JSON_PATH", str(tmp_path / "absent.json"))
    monkeypatch.setattr(context, "CONTEXT_MARKDOWN_PATH", str(tmp_path / "absent.md"))
    monkeypatch.setattr(context, "INSTRUCTION_FILES", (("claude", str(tmp_path / "absent-claude")), ("codex", str(tmp_path / "absent-codex"))))
    monkeypatch.setattr(context, "LAUNCH_RECORD_PATH", str(tmp_path / "absent-version.json"))
    monkeypatch.setattr(context, "WORKSPACE_MARKER_PATH", str(tmp_path / "absent-workspace"))
    monkeypatch.setattr(context, "DOCKER_HOME", str(home), raising=False)
    monkeypatch.setattr(context, "DOCKER_CONTEXT_JSON_PATH", str(stored_json), raising=False)
    monkeypatch.setattr(context, "DOCKER_CONTEXT_MARKDOWN_PATH", str(stored_markdown), raising=False)
    monkeypatch.setattr(context, "DOCKER_INSTRUCTION_FILES", (("claude", str(claude)), ("codex", str(codex))), raising=False)
    sandbox = DockerLocalSandbox(home, stored_json)
    monkeypatch.setattr(context, "_backend", lambda sandbox_id: "docker", raising=False)
    monkeypatch.setattr(context, "_handle", lambda sandbox_id, profile=None, backend=None: sandbox)

    response = context.read_installed_context("docker-sbx_123")

    assert response.available is True
    assert response.inspected_from == str(checkout)
    assert sandbox.workdirs[-1] == str(checkout)
    assert response.workstation.document == context_value.document()
    assert response.workstation.markdown == context_value.markdown()
    assert response.workstation.error is None
    assert response.workstation.json_path == str(stored_json)
    assert response.workstation.markdown_path == str(stored_markdown)
    assert {item.agent: (item.path, item.state) for item in response.instructions} == {
        "claude": (str(claude), "matches"),
        "codex": (str(codex), "matches"),
    }
    assert response.orientation.error is None
    assert response.orientation.report["repository"]["target_dir"] == str(checkout)


def test_a_stopped_docker_sandbox_is_reported_unavailable_and_is_not_inspected(monkeypatch, docker_store):
    client = StoppedClient()
    monkeypatch.setattr(_access, "docker_client", lambda: client)

    response = context.read_installed_context("docker-abc123")

    assert (response.available, response.reason) == (False, "Sandbox is not running.")
    assert client.commands == []


def test_a_docker_sandbox_id_without_a_uid_is_not_found(monkeypatch, docker_store):
    monkeypatch.setattr(_access, "docker_client", lambda: StoppedClient())

    with pytest.raises(HTTPException) as missing:
        context._handle("docker-", None)

    assert missing.value.status_code == 404
