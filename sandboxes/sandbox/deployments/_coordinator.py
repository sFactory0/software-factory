"""The host side of the one-click Deployment Backend upgrade (ADR 0215).

A Deploy Factory Dashboard job whose pinned commit differs from the running Deployment Backend cannot replace the
container that runs it. This module stages the pinned compose file, environment and upgrade script on the Factory
Host, then starts the script detached from both containers. The script (deployment-backend/upgrade.sh) waits for the
Factory Host to be quiescent, installs the pinned revision, verifies it, and completes the handoff.
"""

from __future__ import annotations

import os
import shlex
import subprocess
from collections.abc import Mapping
from pathlib import Path

import httpx

from sandbox.config import resolve_staging_web_ui_credentials
from sandbox.deployment_cli._infra import _registry_login, _render_host_env, _require_github_org
from sandbox.deployments._ghcr import resolve_ghcr_coordinates
from sandbox.infra_deploy import VpsSshConfig, build_ssh_cmd

REMOTE_DIR = "/opt/deployment-backend"
UNKNOWN_REVISION = "unknown"
_WORKER_IMAGE_NAMES = ("DEPLOYMENT_BACKEND_API_IMAGE", "DEPLOYMENT_BACKEND_WORKER_IMAGE")


def running_revision() -> str:
    """The release revision reported by this Deployment Backend (FACTORY_REVISION)."""
    return os.environ.get("FACTORY_REVISION", UNKNOWN_REVISION)


def running_fingerprint() -> str:
    """The Deployment Backend input fingerprint of this running installation."""
    return os.environ.get("FACTORY_ARTIFACT_FINGERPRINT", UNKNOWN_REVISION)


def assert_not_downgrade(values: Mapping[str, str], running: str, target: str, *, client: httpx.Client | None = None) -> None:
    """Refuses a pinned commit that GitHub does not show as the running revision or ahead of it (ADR 0215, decision 6)."""
    if running == UNKNOWN_REVISION:
        return
    from sandbox.release_channel import (
        ReleaseChannelError, official_release_mode, release_channel, version_key,
    )

    if official_release_mode(values):
        chan = release_channel(values)
        try:
            target_release = chan.resolve(commit=target, verify_images=False, current_version=None)
            running_release = chan.resolve(commit=running, verify_images=False, current_version=None)
        except ReleaseChannelError as exc:
            raise RuntimeError(
                f"Could not compare Official Releases for {target[:12]} and {running[:12]}: {exc}"
            ) from None
        if version_key(target_release.manifest.version) < version_key(running_release.manifest.version):
            raise RuntimeError(
                f"Refusing to install Deployment Backend {target[:12]} (Official Release "
                f"{target_release.manifest.version}): it is older than the running "
                f"{running_release.manifest.version}."
            )
        return
    token = (values.get("GH_TOKEN") or "").strip()
    if not token:
        raise RuntimeError("GH_TOKEN is required to compare the pinned commit with the running Deployment Backend.")
    owner, repo = resolve_ghcr_coordinates(values)
    own_client = client is None
    http = client or httpx.Client(timeout=30)
    try:
        response = http.get(
            f"https://api.github.com/repos/{owner}/{repo}/compare/{running}...{target}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=30,
        )
    finally:
        if own_client:
            http.close()
    if response.status_code != 200:
        raise RuntimeError(
            f"Could not compare {target[:12]} with the running Deployment Backend {running[:12]} "
            f"(GitHub answered HTTP {response.status_code})."
        )
    status = response.json().get("status")
    if status not in {"ahead", "identical"}:
        raise RuntimeError(
            f"Refusing to install Deployment Backend {target[:12]}: it is {status} of the running "
            f"{running[:12]} on main, so the coordinator would move backwards."
        )


def _ssh(cfg: VpsSshConfig, script: str, *, input_bytes: bytes | None = None, runner=subprocess.run,
         timeout: int = 180) -> None:
    result = runner(build_ssh_cmd(cfg, script), input=input_bytes, capture_output=True, timeout=timeout, check=False)
    if result.returncode:
        detail = result.stderr.decode(errors="replace") if isinstance(result.stderr, bytes) else str(result.stderr or "")
        raise RuntimeError(f"Factory Host command failed: {detail.strip()[:500]}")


def stage_handoff(cfg: VpsSshConfig, values: Mapping[str, str], source: Path, *, images: Mapping[str, str],
                  fingerprint: str | None = None, revision: str | None = None,
                  runner=subprocess.run) -> None:
    """Writes the pinned environment, compose file and upgrade script beside the running stack, which keeps running."""
    from sandbox.release_channel import official_release_mode

    official = official_release_mode(values)
    compose = (source / "deployment-backend" / "compose.yml").read_bytes()
    script = (source / "deployment-backend" / "upgrade.sh").read_bytes()
    image_env = {name: images[name] for name in _WORKER_IMAGE_NAMES}
    if fingerprint:
        image_env["DEPLOYMENT_BACKEND_FINGERPRINT"] = fingerprint
    if revision:
        image_env["DEPLOYMENT_BACKEND_REVISION"] = revision
    settings = (
        {
            "FACTORY_DEPLOYMENT_CHANNEL": "official-release",
            **(
                {"FACTORY_RELEASE_MANIFEST_URL": str(values["FACTORY_RELEASE_MANIFEST_URL"]).strip()}
                if str(values.get("FACTORY_RELEASE_MANIFEST_URL") or "").strip() else {}
            ),
        }
        if official else _require_github_org(dict(values))
    )
    shared = {"WEB_UI_USERNAME": values.get("WEB_UI_USERNAME", ""), "WEB_UI_PASSWORD": values.get("WEB_UI_PASSWORD", "")}
    environment = _render_host_env(
        {**shared, **resolve_staging_web_ui_credentials(values)}, image_env, settings,
    ).encode("utf-8")
    if not official:
        _registry_login(cfg, values)
    _ssh(cfg, f"umask 077 && mkdir -p {REMOTE_DIR}/incoming && cat > {REMOTE_DIR}/incoming/.env && "
              f"chmod 600 {REMOTE_DIR}/incoming/.env", input_bytes=environment, runner=runner)
    _ssh(cfg, f"umask 022 && cat > {REMOTE_DIR}/incoming/compose.yml", input_bytes=compose, runner=runner)
    _ssh(cfg, f"cat > {REMOTE_DIR}/upgrade.sh.next && chmod 755 {REMOTE_DIR}/upgrade.sh.next && "
              f"mv {REMOTE_DIR}/upgrade.sh.next {REMOTE_DIR}/upgrade.sh", input_bytes=script, runner=runner)


def start_detached_upgrade(cfg: VpsSshConfig, *, job_id: str, commit: str, previous: str, runner=subprocess.run) -> None:
    """Starts the staged upgrade in its own session, so it survives the replacement of this job's container."""
    log = f"{REMOTE_DIR}/.data/state/upgrade-{job_id}.log"
    _ssh(cfg, f"cd {REMOTE_DIR} && setsid -f ./upgrade.sh {shlex.quote(job_id)} {shlex.quote(commit)} "
              f"{shlex.quote(previous)} >> {shlex.quote(log)} 2>&1 < /dev/null", runner=runner)
