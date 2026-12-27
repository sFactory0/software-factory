"""Preview deploy flags and the pinned Vercel CLI fallback (ADR 0203; issue #765)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from sandbox.vercel import _source
from sandbox.vercel._source import VercelCliSource, cli_command

TOKEN = "vercel-secret-token"
PROJECT = "prj-dashboard"
COMMIT = "a" * 40
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


class RecordingRunner:
    """A scripted Vercel CLI that records each argv and answers with one deployment."""

    def __init__(self):
        self.commands: list[list[str]] = []

    def __call__(self, command, **options):
        self.commands.append(list(command))
        payload = {"id": "dpl_1", "url": "dpl-1.vercel.app", "readyState": "QUEUED"}
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(payload), stderr="")


def _export_tracked_file(commit: str, destination: Path) -> None:
    (destination / "tracked.txt").write_text(f"{commit}\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("deployment_environment", "required", "forbidden"),
    [
        ("production", "--prod", "--environment=preview"),
        ("preview", "--environment=preview", "--prod"),
    ],
)
def test_release_selects_exactly_one_environment_flag(
    tmp_path, monkeypatch, deployment_environment, required, forbidden,
):
    monkeypatch.setenv("VERCEL_CLI", "vercel")
    runner = RecordingRunner()
    source = VercelCliSource(
        tmp_path, TOKEN, runner=runner, environment={"HOME": str(tmp_path)}, exporter=_export_tracked_file,
    )

    source.deploy(COMMIT, PROJECT, deployment_environment=deployment_environment)

    command = runner.commands[0]
    assert required in command
    assert forbidden not in command
    assert not any(argument.startswith("--target") for argument in command)
    assert command[command.index("--project") + 1] == PROJECT


def test_release_defaults_to_the_unchanged_production_command(tmp_path, monkeypatch):
    monkeypatch.setenv("VERCEL_CLI", "vercel")
    runner = RecordingRunner()
    source = VercelCliSource(
        tmp_path, TOKEN, runner=runner, environment={"HOME": str(tmp_path)}, exporter=_export_tracked_file,
    )

    source.deploy(COMMIT, PROJECT)

    assert runner.commands[0] == [
        "vercel", "deploy", "--prod", "--yes", "--no-wait", "--json", "--project", PROJECT,
        "--build-env", f"NEXT_PUBLIC_DASHBOARD_COMMIT={COMMIT}",
        "--build-env", f"FACTORY_RELEASE_COMMIT={COMMIT}",
        "--meta", f"factoryCommit={COMMIT}",
    ]


def test_release_refuses_an_unknown_environment_before_exporting_anything(tmp_path, monkeypatch):
    monkeypatch.setenv("VERCEL_CLI", "vercel")
    exported: list[str] = []
    runner = RecordingRunner()
    source = VercelCliSource(
        tmp_path, TOKEN, runner=runner, exporter=lambda commit, _destination: exported.append(commit),
    )

    with pytest.raises(ValueError, match="staging"):
        source.deploy(COMMIT, PROJECT, deployment_environment="staging")

    assert exported == []
    assert runner.commands == []


def test_cli_falls_back_to_the_pinned_npx_package(monkeypatch):
    monkeypatch.delenv("VERCEL_CLI", raising=False)
    monkeypatch.setattr(_source.shutil, "which", lambda name: "/usr/bin/npx" if name == "npx" else None)

    assert cli_command() == ["npx", "--yes", "vercel@69.1.0"]


def test_cli_prefers_an_installed_vercel_binary(monkeypatch):
    monkeypatch.delenv("VERCEL_CLI", raising=False)
    monkeypatch.setattr(_source.shutil, "which", lambda name: f"/usr/bin/{name}")

    assert cli_command() == ["vercel"]


@pytest.mark.parametrize("dockerfile", ["sandboxes/Dockerfile", "deployment-backend/Dockerfile"])
def test_the_cli_fallback_pin_matches_the_images_that_install_the_cli(dockerfile):
    """The fallback and each image install one CLI version; a drift would change the Preview flags."""
    text = (REPOSITORY_ROOT / dockerfile).read_text(encoding="utf-8")
    pinned = re.findall(r"vercel(?:@|-)(\d+\.\d+\.\d+)", text)

    assert pinned == ["69.1.0"]
    assert _source._CLI_PACKAGE == f"vercel@{pinned[0]}"
