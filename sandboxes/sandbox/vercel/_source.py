"""Deploy one pinned commit to a Vercel project with the CLI source upload (ADR 0203).

A release is the tracked files of one Git commit, exported with ``git archive``
into an empty directory. The directory is handed to ``vercel deploy`` as the
project source, so no credential, untracked file, dependency directory, or local
build output can reach Vercel. The token travels in the child environment, never
in the argument list, and a provider error is redacted before it is shown.
"""

from __future__ import annotations

import io
import json
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from sandbox.vercel._service import VercelError

_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_TIMEOUT_SECONDS = 900


@dataclass(frozen=True)
class SourceDeployment:
    """The deployment identifiers the Vercel CLI printed for one project."""

    id: str
    url: str | None
    state: str | None


def export_commit(repository_root: Path, commit: str, destination: Path) -> None:
    """Write exactly the tracked files of ``commit`` into an empty directory."""
    if not _COMMIT.fullmatch(commit):
        raise VercelError("A full 40-character commit is required for a dashboard release.", status=400)
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        raise VercelError("The dashboard source directory must be empty before the commit is exported.", status=500)
    result = subprocess.run(
        ["git", "-C", str(repository_root), "archive", "--format=tar", commit],
        check=False,
        capture_output=True,
    )
    if result.returncode != 0:
        raise VercelError(
            f"Commit {commit} is not available in this checkout. Fetch it, then retry the release.",
            status=404,
        )
    try:
        with tarfile.open(fileobj=io.BytesIO(result.stdout), mode="r:") as archive:
            archive.extractall(destination, filter="data")
    except (tarfile.TarError, OSError) as exc:
        raise VercelError(f"The commit's source archive could not be extracted ({exc.__class__.__name__}).") from None


def cli_command() -> list[str]:
    """The installed Vercel CLI, an explicit override, or a pinned npx fallback."""
    override = (os.environ.get("VERCEL_CLI") or "").strip()
    if override:
        return shlex.split(override)
    if shutil.which("vercel"):
        return ["vercel"]
    if shutil.which("npx"):
        return ["npx", "--yes", "vercel"]
    raise VercelError(
        "The Vercel CLI is not installed. Install it on the Factory Host or set VERCEL_CLI.",
        status=503,
    )


class VercelCliSource:
    """Export a commit and let the Vercel CLI upload it to one project."""

    def __init__(
        self,
        repository_root: Path,
        token: str,
        *,
        scope: str | None = None,
        runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        environment: Mapping[str, str] | None = None,
    ):
        self.repository_root = repository_root
        self.token = token
        self.scope = scope
        self.runner = runner
        self.environment = environment

    def deploy(self, commit: str, project_id: str) -> SourceDeployment:
        command = [
            *cli_command(),
            "deploy",
            "--prod",
            "--yes",
            "--no-wait",
            "--json",
            "--project",
            project_id,
            "--build-env",
            f"NEXT_PUBLIC_DASHBOARD_COMMIT={commit}",
            "--meta",
            f"factoryCommit={commit}",
        ]
        if self.scope:
            command += ["--scope", self.scope]
        # The CLI reads VERCEL_TOKEN from the environment, so the secret never enters argv.
        env = {
            **dict(self.environment if self.environment is not None else os.environ),
            "VERCEL_TOKEN": self.token,
            "CI": "1",
            "VERCEL_TELEMETRY_DISABLED": "1",
        }
        with tempfile.TemporaryDirectory(prefix="factory-vercel-source-") as temporary:
            tree = Path(temporary)
            export_commit(self.repository_root, commit, tree)
            result = self.runner(
                command,
                cwd=tree,
                env=env,
                capture_output=True,
                text=True,
                timeout=_TIMEOUT_SECONDS,
                check=False,
            )
        return _deployment(result, self.token)


def _deployment(result: subprocess.CompletedProcess, token: str) -> SourceDeployment:
    if result.returncode != 0:
        detail = _safe((result.stderr or "") + "\n" + (result.stdout or ""), token)
        raise VercelError(f"The Vercel CLI could not deploy the dashboard. {detail}".strip())
    payload = _json(result.stdout or "", token)
    deployment = payload.get("deployment") if isinstance(payload.get("deployment"), dict) else payload
    identifier = str(deployment.get("id") or "").strip()
    if not identifier:
        raise VercelError("The Vercel CLI reported a deployment without an id.")
    return SourceDeployment(
        id=identifier,
        url=_absolute_url(deployment.get("url")),
        state=str(deployment.get("readyState") or "") or None,
    )


def _json(output: str, token: str) -> dict:
    text = output.strip()
    if not text:
        raise VercelError("The Vercel CLI returned no deployment result.")
    try:
        value = json.loads(text)
    except ValueError:
        start = text.find("{")
        try:
            value = json.loads(text[start:]) if start >= 0 else None
        except ValueError:
            value = None
    if not isinstance(value, dict):
        raise VercelError("The Vercel CLI returned an unreadable deployment result.")
    if value.get("status") == "error":
        detail = _safe(str(value.get("message") or "no detail"), token)
        raise VercelError(f"The Vercel CLI reported an error: {detail}.")
    return value


def _absolute_url(value: object) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    return text if text.startswith(("https://", "http://")) else f"https://{text}"


def _safe(text: str, token: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    detail = " ".join(lines[-4:])
    if token:
        detail = detail.replace(token, "<redacted>")
    return detail[:500]
