"""Upload a compiled static site to a Vercel project as a prebuilt Build Output API v3 deployment.

The Vercel CLI receives only ``.vercel/output`` (``config.json`` with version 3 and the site under
``static/``), so Vercel serves the exact files Zensical built on the Factory Host and runs no build.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

from sandbox.vercel._errors import VercelError
from sandbox.vercel._source import SourceDeployment, _deployment, cli_command

_TIMEOUT_SECONDS = 900


def write_prebuilt_output(site_dir: Path, output_dir: Path) -> Path:
    """Place a compiled site under ``.vercel/output/static`` with a version 3 config."""
    if not site_dir.is_dir():
        raise VercelError("The compiled documentation site directory does not exist.", status=500)
    if output_dir.exists() and any(output_dir.iterdir()):
        raise VercelError("The Vercel build output directory must be empty.", status=500)
    output_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(site_dir, output_dir / "static")
    (output_dir / "config.json").write_text(
        json.dumps({"version": 3}, indent=2) + "\n",
        encoding="utf-8",
    )
    return output_dir


class VercelCliPrebuilt:
    """Upload one compiled directory to an existing Vercel project without a Vercel build."""

    def __init__(
        self,
        token: str,
        *,
        scope: str | None = None,
        runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        environment: Mapping[str, str] | None = None,
        cli: list[str] | None = None,
        timeout: int = _TIMEOUT_SECONDS,
    ):
        self.token = token
        self.scope = scope
        self.runner = runner
        self.environment = environment
        self.cli = cli
        self.timeout = timeout

    def deploy(self, site_dir: Path, project_id: str, commit: str) -> SourceDeployment:
        command = [
            *(self.cli or cli_command()),
            "deploy",
            "--prebuilt",
            "--prod",
            "--yes",
            "--no-wait",
            "--json",
            "--project",
            project_id,
            "--meta",
            f"factoryCommit={commit}",
        ]
        if self.scope:
            command += ["--scope", self.scope]
        # The Vercel CLI reads VERCEL_TOKEN from the environment, so the secret never enters argv.
        env = {
            **dict(self.environment if self.environment is not None else os.environ),
            "VERCEL_TOKEN": self.token,
            "CI": "1",
            "VERCEL_TELEMETRY_DISABLED": "1",
        }
        with tempfile.TemporaryDirectory(prefix="factory-docs-vercel-") as temporary:
            output = Path(temporary) / ".vercel" / "output"
            write_prebuilt_output(site_dir, output)
            result = self.runner(
                command,
                cwd=temporary,
                env=env,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        return _deployment(result, self.token, subject="the documentation site")
