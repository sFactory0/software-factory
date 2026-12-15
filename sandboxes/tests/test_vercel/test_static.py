"""Vercel CLI prebuilt documentation uploads."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from sandbox.vercel._errors import VercelError
from sandbox.vercel._static import VercelCliPrebuilt

TOKEN = "vercel-secret-token"
PROJECT = "prj-docs"
COMMIT = "a" * 40


class FakeRunner:
    def __init__(self, *, payload=None, returncode=0, stderr=""):
        self.payload = payload
        self.returncode = returncode
        self.stderr = stderr
        self.calls = []
        self.files = {}

    def __call__(self, command, **options):
        cwd = Path(options["cwd"])
        self.files = {
            str(path.relative_to(cwd)): path.read_text(encoding="utf-8")
            for path in sorted(cwd.rglob("*"))
            if path.is_file()
        }
        self.calls.append({"command": command, **options})
        stdout = "" if self.payload is None else json.dumps(self.payload)
        return subprocess.CompletedProcess(command, self.returncode, stdout=stdout, stderr=self.stderr)


def test_prebuilt_upload_writes_the_site_into_the_build_output_and_keeps_the_token_off_argv(
    tmp_path, monkeypatch,
):
    site = tmp_path / "site"
    (site / "guides").mkdir(parents=True)
    (site / "index.html").write_text("<h1>Factory Docs</h1>", encoding="utf-8")
    (site / "guides" / "index.html").write_text("<h1>Guide</h1>", encoding="utf-8")
    (site / "deploy-info.json").write_text('{"commit":"' + COMMIT + '"}\n', encoding="utf-8")
    monkeypatch.setenv("VERCEL_CLI", "vercel")
    runner = FakeRunner(payload={"id": "dpl_1", "url": "dpl-1.vercel.app", "readyState": "QUEUED"})

    deployed = VercelCliPrebuilt(
        TOKEN, scope="team_1", runner=runner, environment={"HOME": str(tmp_path)},
    ).deploy(site, PROJECT, COMMIT)

    call = runner.calls[0]
    command = call["command"]
    assert command[:2] == ["vercel", "deploy"]
    for flag in ("--prebuilt", "--prod", "--yes", "--no-wait", "--json"):
        assert flag in command
    assert command[command.index("--project") + 1] == PROJECT
    assert command[command.index("--meta") + 1] == f"factoryCommit={COMMIT}"
    assert command[command.index("--scope") + 1] == "team_1"
    assert all(TOKEN not in argument for argument in command)
    assert call["env"]["VERCEL_TOKEN"] == TOKEN
    assert call["env"]["CI"] == "1"
    assert runner.files[".vercel/output/config.json"] == json.dumps({"version": 3}, indent=2) + "\n"
    assert runner.files[".vercel/output/static/index.html"] == "<h1>Factory Docs</h1>"
    assert runner.files[".vercel/output/static/guides/index.html"] == "<h1>Guide</h1>"
    assert deployed.id == "dpl_1"
    assert deployed.url == "https://dpl-1.vercel.app"
    assert deployed.state == "QUEUED"


def test_prebuilt_upload_redacts_the_token_from_a_failure(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("docs", encoding="utf-8")
    monkeypatch.setenv("VERCEL_CLI", "vercel")
    runner = FakeRunner(returncode=1, stderr=f"Error: invalid token {TOKEN}\n")

    with pytest.raises(VercelError) as error:
        VercelCliPrebuilt(TOKEN, runner=runner).deploy(site, PROJECT, COMMIT)

    assert "documentation site" in str(error.value)
    assert "<redacted>" in str(error.value)
    assert TOKEN not in str(error.value)
