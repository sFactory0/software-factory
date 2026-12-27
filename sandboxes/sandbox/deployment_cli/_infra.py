"""Bootstrap and upgrade the independent Deployment Backend Compose project."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

from sandbox import host_ssh
from sandbox.backend_addresses import DEFAULT_FACTORY_BACKEND_CONTAINER
from sandbox.factory_instance import PRODUCTION_DATA_DIR
from sandbox.factory_reservations import ReservationError
from sandbox.factory_reservations._remote import report_refusal, reserve_scope
from sandbox.infra_deploy import build_ssh_cmd, resolve_vps_ssh_config
from sandbox.source_transfer import stream_source_archive
from sandbox.deployments._ghcr import ensure_stack_images, ghcr_registry_env
from sandbox.config import (
    parse_env_file,
    resolve_factory_root,
    resolve_staging_web_ui_credentials,
    resolve_web_ui_credentials,
)
from sandbox.app_deploy._config import serialize_dotenv

REMOTE_DIR = "/opt/deployment-backend"
# Every host stack joins the external network dbhost-network, and compose does not create it. The backend install
# runs first on a fresh host, so it creates the network when it is missing.
NETWORK_PREFLIGHT = (
    "docker network inspect dbhost-network >/dev/null 2>&1 || docker network create dbhost-network >/dev/null && "
)


def _registry_login(config, values):
    token = values.get("GHCR_TOKEN") or values.get("GH_TOKEN")
    if not token:
        return
    username = values.get("GHCR_USERNAME") or "x-access-token"
    result = subprocess.run(
        build_ssh_cmd(config, f"docker login ghcr.io -u {shlex.quote(username)} --password-stdin"),
        input=token.encode(), capture_output=True, check=False,
    )
    if result.returncode:
        raise RuntimeError("Factory Host could not authenticate to GHCR")


FACTORY_BACKEND_CONTAINER = DEFAULT_FACTORY_BACKEND_CONTAINER


def _deployer_marker(root: Path, env: dict[str, str], commit: str) -> str:
    """The pinned commit's Deployment Dashboard input marker, resolved before the Deployment Backend is replaced."""
    from sandbox.dashboards_vercel_cli import _input_fingerprints

    marker = _input_fingerprints(root, env, commit).get("deployer")
    if not marker:
        raise RuntimeError(
            f"Could not resolve the Deployment Dashboard input marker for {commit[:12]}; "
            "the Deployment Backend was not changed."
        )
    return marker


def _recorded_deployer_submission(stdout: str, commit: str, marker: str) -> bool:
    """True when the CLI's JSON status shows this commit's deployer submission saved with its input marker."""
    try:
        status = json.loads(stdout)
    except ValueError:
        return False
    data = status.get("data") if isinstance(status, dict) else None
    if not isinstance(data, dict):
        return False
    targets = data.get("target_kinds")
    deployments = data.get("deployments") if isinstance(data.get("deployments"), dict) else {}
    deployer = deployments.get("deployer") if isinstance(deployments.get("deployer"), dict) else {}
    markers = data.get("input_fingerprints") if isinstance(data.get("input_fingerprints"), dict) else {}
    return (
        data.get("commit") == commit
        and isinstance(targets, list) and "deployer" in targets
        and bool(data.get("submitted_at"))
        and bool(deployer.get("id"))
        and markers.get("deployer") == marker
    )


def _release_deployer(config, env: dict[str, str], commit: str, marker: str) -> None:
    """Submits the Deployment Dashboard through the Factory Backend, which saves the marker (as the Core Deployment Stack)."""
    container = env.get("FACTORY_BACKEND_CONTAINER_NAME") or FACTORY_BACKEND_CONTAINER
    command = (
        f"docker exec {shlex.quote(container)} python -m sandbox.dashboards_vercel_cli --deploy "
        f"--kind deployer --commit {shlex.quote(commit)} --input-fingerprint {shlex.quote(marker)}"
    )
    upgraded = "the Deployment Backend was upgraded"
    try:
        result = subprocess.run(build_ssh_cmd(config, command), capture_output=True, text=True, check=False, timeout=900)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"The Vercel Deployment Dashboard release timed out; {upgraded}.") from exc
    if result.returncode:
        detail = (result.stdout or result.stderr or "").strip()[-500:]
        raise RuntimeError(f"The Vercel Deployment Dashboard release failed; {upgraded}. {detail}")
    # Exit 0 alone is not proof: the CLI must print the saved release recording this submission (issue #775).
    if not _recorded_deployer_submission(result.stdout or "", commit, marker):
        raise RuntimeError(
            f"The Vercel Deployment Dashboard submission was not recorded for {commit[:12]}; "
            "the Deployment Backend was already upgraded. Run `modal-sandbox infra dashboards --status` to read the saved release."
        )
    print(
        f"Vercel Deployment Dashboard submitted at {commit[:12]} with its input marker recorded. "
        "Run `modal-sandbox infra dashboards --refresh` until the deployer reports verified."
    )


def _require_github_org(env: dict[str, str]) -> dict[str, str]:
    """GH_ORG_NAME is non-secret; the API names the repository for the Commit Comparison."""
    org = (env.get("GH_ORG_NAME") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", org):
        raise ValueError("Set a valid GH_ORG_NAME; the Deployment Backend API needs it to look up commits on GitHub.")
    return {"GH_ORG_NAME": org}


def _require_registry_token(env: dict[str, str]) -> None:
    """Non-official runs pull sha images from ghcr.io, so GHCR_TOKEN or GH_TOKEN must be set before any SSH step (issue #905)."""
    if ghcr_registry_env(env):
        return
    raise ValueError(
        "GHCR_TOKEN and GH_TOKEN are both unset, so this environment cannot verify the Deployment Backend images on ghcr.io. "
        "Deploy the Core Deployment Stack from the Factory Dashboard (Factory Settings → Deployment → Deploy Core Deployment Stack), "
        "or run this command on the Factory Host."
    )


def _render_host_env(credentials: dict[str, str], images: dict[str, str], settings: dict[str, str]) -> str:
    required = {"WEB_UI_USERNAME", "WEB_UI_PASSWORD", "DEPLOYMENT_BACKEND_API_IMAGE", "DEPLOYMENT_BACKEND_WORKER_IMAGE"}
    values = {**credentials, **images, **settings}
    unusable = sorted(name for name in required if not values.get(name) or "replace-with" in values[name])
    if unusable:
        raise ValueError(
            "Factory Host Deployment Backend environment is missing real credentials, pinned images, or settings: "
            + ", ".join(unusable)
        )
    safe_values = {key: values[key] for key in required}
    # The docs worker mounts the Production data directory; the rendered env names it explicitly (issue #765).
    safe_values["FACTORY_DATA_DIR"] = values.get("FACTORY_DATA_DIR") or PRODUCTION_DATA_DIR
    for name in ("DEPLOYMENT_BACKEND_FINGERPRINT", "DEPLOYMENT_BACKEND_REVISION", "GH_ORG_NAME",
                 "FACTORY_DEPLOYMENT_CHANNEL", "FACTORY_RELEASE_MANIFEST_URL"):
        if values.get(name):
            if "replace-with" in str(values[name]):
                raise ValueError(f"Factory Host Deployment Backend environment is missing a real value for {name}.")
            safe_values[name] = values[name]
    # The Preview Factory's own pair rides with the shared pair when the environment sets it (ADR 0212, decision 7).
    staging = resolve_staging_web_ui_credentials(values)
    if any("replace-with" in value for value in staging.values()):
        raise ValueError("Factory Host Deployment Backend environment is missing a real value for STAGING_WEB_UI_*.")
    safe_values.update(staging)
    # Compose expands dollar references in dotenv values; $$ preserves a literal dollar.
    for name in ("WEB_UI_USERNAME", "WEB_UI_PASSWORD", *staging):
        safe_values[name] = safe_values[name].replace("$", "$$")
    return serialize_dotenv({key: safe_values[key] for key in sorted(safe_values)})


def _deployment_source(root: Path, commit: str, env: dict[str, str], official: bool):
    """Return (deployment-backend source directory, official image vars or None, cleanup callback)."""
    if not official:
        return root / "deployment-backend", None, lambda: None
    from sandbox.release_channel import release_channel, release_image_vars_for, resolve_release_for_deployment

    temporary = tempfile.TemporaryDirectory(prefix="factory-official-release-")
    channel = release_channel(env)
    release = resolve_release_for_deployment(env, commit=commit, channel=channel)
    destination = Path(temporary.name) / "source"
    channel.fetch_source(release, destination)
    return destination / "deployment-backend", release_image_vars_for(release, stack="core-deployment"), temporary.cleanup


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="modal-sandbox infra deployment-backend")
    parser.add_argument("action", choices=("deploy", "bootstrap", "upgrade"))
    parser.add_argument("--host")
    parser.add_argument("--user")
    parser.add_argument("--port", type=int)
    parser.add_argument("--key")
    parser.add_argument("--commit", help="Pinned source commit to deploy (defaults to current clean commit)")
    args = parser.parse_args(argv)
    try:
        from sandbox.release_channel import OFFICIAL_RELEASE_MODE, official_release_mode

        root = resolve_factory_root()
        dotenv = parse_env_file(root / ".env")
        env = {**dotenv, **os.environ}
        official = official_release_mode(env)
        settings = {} if official else _require_github_org(env)
        if not official:
            _require_registry_token(env)
        if official:
            settings["FACTORY_DEPLOYMENT_CHANNEL"] = OFFICIAL_RELEASE_MODE
            if env.get("FACTORY_RELEASE_MANIFEST_URL"):
                settings["FACTORY_RELEASE_MANIFEST_URL"] = env["FACTORY_RELEASE_MANIFEST_URL"]
        host = args.host or host_ssh.read(env, host_ssh.HOST)
        if not host:
            raise ValueError("Set FACTORY_HOST_SSH_HOST or pass --host.")
        private_key = host_ssh.read(env, host_ssh.PRIVATE_KEY)
        key_path = args.key or host_ssh.read(env, host_ssh.KEY)
        if key_path and not Path(key_path).expanduser().is_absolute():
            key_path = str(root / Path(key_path).expanduser())
        config = resolve_vps_ssh_config(host=host,
            user=args.user or host_ssh.read(env, host_ssh.USER),
            port=args.port or int(host_ssh.read(env, host_ssh.PORT, "22") or "22"),
            key_path=key_path,
            private_key=private_key, dotenv=env, remote_dir=REMOTE_DIR)
        if args.commit:
            commit = args.commit
        elif official:
            from sandbox.deployments._source import resolve_main

            commit = resolve_main(env)
        else:
            commit = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
        if len(commit) != 40:
            raise ValueError("Deployment Backend images require a full 40-character commit SHA.")
        # Resolved before anything is replaced, so an unknown marker fails the upgrade with the old stack still running.
        deployer_marker = _deployer_marker(root, env, commit) if args.action == "upgrade" else None
        # The Production Factory's .data, which the docs worker reads; FACTORY_DATA_DIR overrides it (issue #765).
        data_dir = (env.get("FACTORY_DATA_DIR") or "").strip() or PRODUCTION_DATA_DIR
        preflight = f"docker info >/dev/null && mkdir -p {shlex.quote(REMOTE_DIR)} && chmod 700 {shlex.quote(REMOTE_DIR)}"
        subprocess.run(build_ssh_cmd(config, preflight), check=True)
        source, official_images, cleanup = _deployment_source(root, commit, env, official)
        try:
            stream_source_archive(
                ["tar", "-C", str(source), "-cf", "-", "compose.yml", ".env.example", "upgrade.sh", "deployment-stack.sh"],
                build_ssh_cmd(config, f"tar -C {shlex.quote(REMOTE_DIR)} -xf -"), timeout=180,
            )
            remote = (
                f"cd {shlex.quote(REMOTE_DIR)} && "
                f"mkdir -p .data/state .data/snapshots {shlex.quote(data_dir)} && "
                f"chmod 700 .data .data/state .data/snapshots {shlex.quote(data_dir)} && "
                + NETWORK_PREFLIGHT
                + "umask 077 && cat > .env && chmod 600 .env && "
            )
            if args.action == "upgrade":
                remote += ("docker compose --env-file .env -p deployment-backend -f compose.yml run --rm --no-deps "
                           "--entrypoint python dashboard-worker -m sandbox.deployment_cli._operator upgrade-check && ")
            if official:
                images = official_images or {}
            else:
                images = ensure_stack_images("deployment-backend", commit, gh_token=env.get("GH_TOKEN"), env=env, log=print)
                _registry_login(config, env)
            credentials = {
                **resolve_web_ui_credentials(root, env=env, enforce=True),
                **resolve_staging_web_ui_credentials(env),
            }
            initial_env = _render_host_env(credentials, images, settings)
            remote += (
                "docker compose --env-file .env -p deployment-backend -f compose.yml config >/dev/null && "
                "docker compose --env-file .env -p deployment-backend -f compose.yml pull && "
                "docker compose --env-file .env -p deployment-backend -f compose.yml up -d --remove-orphans"
            )
            # Every action of this command installs the stack that holds the ledger, so it may run before the ledger exists.
            with reserve_scope("host", f"Deployment Backend {args.action}", config=config, allow_not_installed=True):
                subprocess.run(build_ssh_cmd(config, remote), input=initial_env.encode(), check=True)
                if deployer_marker:
                    _release_deployer(config, env, commit, deployer_marker)
            print(f"Deployment Backend {args.action} finished at {REMOTE_DIR} using pinned images for {commit[:12]}.")
            return 0
        finally:
            cleanup()
    except ReservationError as exc:
        return report_refusal(exc)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Deployment Backend installation failed: {exc}", file=sys.stderr)
        return 1
