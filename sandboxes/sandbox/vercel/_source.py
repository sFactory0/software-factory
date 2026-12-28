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

import httpx

from sandbox.host_service._tools import HOST_SERVICE_ENV, TOOLS_DIR_ENV
from sandbox.vercel._errors import VercelPreCliError
from sandbox.vercel._service import VercelError
from shared.image._manifest import manifest

_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_TIMEOUT_SECONDS = 900
# The CLI version the sandbox and Factory Backend images install. Its `deploy --help` lists `--environment`.
_CLI_PACKAGE = f"vercel@{manifest.versions.vercel_version}"
_ENVIRONMENT_FLAGS = {"production": ["--prod"], "preview": ["--environment=preview"]}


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


def export_github_commit(
    commit: str,
    destination: Path,
    *,
    token: str,
    org: str,
    repo: str | None = None,
    http_client: httpx.Client | None = None,
) -> None:
    """Export one exact commit from GitHub when the caller has no local checkout."""
    if not _COMMIT.fullmatch(commit or ""):
        raise VercelError("A full 40-character commit is required for a dashboard release.", status=400)
    if not token.strip() or not org.strip():
        raise VercelError("GitHub access is required to export the dashboard source.", status=503)
    if repo is None:
        from sandbox.provenance import FACTORY_REPOSITORY_NAME

        repo = FACTORY_REPOSITORY_NAME
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        raise VercelError("The dashboard source directory must be empty before the commit is exported.", status=500)
    url = f"https://api.github.com/repos/{org}/{repo}/tarball/{commit}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "software-factory-vercel-dashboard",
    }
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=120, follow_redirects=True)
    try:
        response = client.get(url, headers=headers, timeout=120, follow_redirects=True)
    except httpx.HTTPError as exc:
        raise VercelError(f"GitHub could not export commit {commit} for the dashboard release ({type(exc).__name__}).") from None
    finally:
        if own_client:
            client.close()
    if response.status_code == 404:
        raise VercelError(
            f"Commit {commit} is not available in {org}/{repo}; fetch it, then retry the release.",
            status=404,
        )
    if response.status_code >= 400:
        raise VercelError(
            f"GitHub refused the dashboard source export for {commit} (HTTP {response.status_code}).",
            status=502,
        )
    try:
        with tarfile.open(fileobj=io.BytesIO(response.content), mode="r:gz") as archive:
            with tempfile.TemporaryDirectory(prefix="factory-vercel-github-") as temporary:
                root = Path(temporary)
                archive.extractall(root, filter="data")
                entries = [entry for entry in root.iterdir()]
                if len(entries) != 1 or not entries[0].is_dir():
                    raise VercelError("The GitHub source archive did not contain one root folder.", status=502)
                for child in entries[0].iterdir():
                    shutil.move(str(child), str(destination / child.name))
    except (tarfile.TarError, OSError) as exc:
        raise VercelError(f"The GitHub source archive could not be extracted ({type(exc).__name__}).") from exc


def cli_command() -> list[str]:
    """The override, the release-local pinned CLI on host-service paths, or the developer fallback."""
    override = (os.environ.get("VERCEL_CLI") or "").strip()
    if override:
        return shlex.split(override)
    host_service = (os.environ.get(HOST_SERVICE_ENV) or "").strip() == "1"
    tools_dir = (os.environ.get(TOOLS_DIR_ENV) or "").strip()
    if host_service or tools_dir:
        if tools_dir:
            binary = Path(tools_dir) / "node" / "bin" / "vercel"
            if binary.is_file() and os.access(binary, os.X_OK):
                return [str(binary)]
        raise VercelError(
            f"The pinned Vercel CLI ({_CLI_PACKAGE}) is not installed in the Factory Backend "
            "host-service release tools. Reinstall or update the host-service release.",
            status=503,
        )
    if shutil.which("vercel"):
        return ["vercel"]
    if shutil.which("npx"):
        return ["npx", "--yes", _CLI_PACKAGE]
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
        exporter: Callable[[str, Path], None] | None = None,
    ):
        self.repository_root = repository_root
        self.token = token
        self.scope = scope
        self.runner = runner
        self.environment = environment
        self.exporter = exporter

    def deploy(
        self, commit: str, project_id: str, *, deployment_environment: str = "production",
    ) -> SourceDeployment:
        if deployment_environment not in _ENVIRONMENT_FLAGS:
            raise ValueError(f"Unknown Vercel deployment environment '{deployment_environment}'.")
        try:
            command = [
                *cli_command(),
                "deploy",
                *_ENVIRONMENT_FLAGS[deployment_environment],
                "--yes",
                "--no-wait",
                "--json",
                "--project",
                project_id,
                "--build-env",
                f"NEXT_PUBLIC_DASHBOARD_COMMIT={commit}",
                "--build-env",
                f"FACTORY_RELEASE_COMMIT={commit}",
                "--meta",
                f"factoryCommit={commit}",
            ]
            if self.scope:
                command += ["--scope", self.scope]
        except Exception as exc:  # noqa: BLE001 - the CLI never started, so no deployment can exist
            raise _pre_cli_error(exc) from None
        # The CLI reads VERCEL_TOKEN from the environment, so the secret never enters argv.
        env = {
            **dict(self.environment if self.environment is not None else os.environ),
            "VERCEL_TOKEN": self.token,
            "CI": "1",
            "VERCEL_TELEMETRY_DISABLED": "1",
        }
        with tempfile.TemporaryDirectory(prefix="factory-vercel-source-") as temporary:
            tree = Path(temporary)
            try:
                if self.exporter is not None:
                    self.exporter(commit, tree)
                else:
                    export_commit(self.repository_root, commit, tree)
            except Exception as exc:  # noqa: BLE001 - the CLI never started, so no deployment can exist
                raise _pre_cli_error(exc) from None
            try:
                result = self.runner(
                    command,
                    cwd=tree,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=_TIMEOUT_SECONDS,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                raise VercelError(
                    f"The Vercel CLI timed out after {_TIMEOUT_SECONDS}s; the deployment outcome is uncertain.",
                    status=504,
                ) from None
            except OSError as exc:
                raise VercelPreCliError(
                    f"The Vercel CLI could not start. {str(exc).strip() or type(exc).__name__}",
                    status=503,
                ) from None
        return _deployment(result, self.token)


def _pre_cli_error(exc: Exception) -> VercelPreCliError:
    if isinstance(exc, VercelPreCliError):
        return exc
    if isinstance(exc, VercelError):
        return VercelPreCliError(str(exc), status=exc.status, code=exc.code)
    return VercelPreCliError(str(exc).strip() or type(exc).__name__, status=502)


def _deployment(
    result: subprocess.CompletedProcess, token: str, *, subject: str = "the dashboard",
) -> SourceDeployment:
    if result.returncode != 0:
        detail = _safe((result.stderr or "") + "\n" + (result.stdout or ""), token)
        raise VercelError(f"The Vercel CLI could not deploy {subject}. {detail}".strip())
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
