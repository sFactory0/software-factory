"""Bootstrap and upgrade the independent Deployment Backend Compose project."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

from sandbox import host_ssh
from sandbox.factory_reservations import ReservationError
from sandbox.factory_reservations._remote import report_refusal, reserve_scope
from sandbox.infra_deploy import build_ssh_cmd, resolve_vps_ssh_config
from sandbox.source_transfer import stream_source_archive
from sandbox.deployments._ghcr import ensure_stack_images
from sandbox.config import parse_env_file, resolve_factory_root, resolve_web_ui_credentials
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


def _require_github_org(env: dict[str, str]) -> dict[str, str]:
    """GH_ORG_NAME is non-secret; the API names the repository for the Commit Comparison."""
    org = (env.get("GH_ORG_NAME") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", org):
        raise ValueError("Set a valid GH_ORG_NAME; the Deployment Backend API needs it to look up commits on GitHub.")
    return {"GH_ORG_NAME": org}


def _render_host_env(credentials: dict[str, str], images: dict[str, str], settings: dict[str, str]) -> str:
    required = {"WEB_UI_USERNAME", "WEB_UI_PASSWORD", "DEPLOYMENT_BACKEND_API_IMAGE", "DEPLOYMENT_BACKEND_WORKER_IMAGE", "GH_ORG_NAME"}
    values = {**credentials, **images, **settings}
    unusable = sorted(name for name in required if not values.get(name) or "replace-with" in values[name])
    if unusable:
        raise ValueError(
            "Factory Host Deployment Backend environment is missing real credentials, pinned images, or settings: "
            + ", ".join(unusable)
        )
    safe_values = {key: values[key] for key in required}
    for name in ("DEPLOYMENT_BACKEND_FINGERPRINT", "DEPLOYMENT_BACKEND_REVISION"):
        if values.get(name):
            safe_values[name] = values[name]
    # Compose expands dollar references in dotenv values; $$ preserves a literal dollar.
    for name in ("WEB_UI_USERNAME", "WEB_UI_PASSWORD"):
        safe_values[name] = safe_values[name].replace("$", "$$")
    return serialize_dotenv({key: safe_values[key] for key in sorted(safe_values)})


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
        root = resolve_factory_root()
        dotenv = parse_env_file(root / ".env")
        env = {**dotenv, **os.environ}
        settings = _require_github_org(env)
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
        commit = args.commit or subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
        if len(commit) != 40:
            raise ValueError("Deployment Backend images require a full 40-character commit SHA.")
        preflight = f"docker info >/dev/null && mkdir -p {shlex.quote(REMOTE_DIR)} && chmod 700 {shlex.quote(REMOTE_DIR)}"
        subprocess.run(build_ssh_cmd(config, preflight), check=True)
        source = root / "deployment-backend"
        stream_source_archive(
            ["tar", "-C", str(source), "-cf", "-", "compose.yml", ".env.example", "upgrade.sh", "deployment-stack.sh"],
            build_ssh_cmd(config, f"tar -C {shlex.quote(REMOTE_DIR)} -xf -"), timeout=180,
        )
        remote = (
            f"cd {shlex.quote(REMOTE_DIR)} && "
            "mkdir -p .data/state .data/snapshots ../sandbox-dashboard/.data && "
            "chmod 700 .data .data/state .data/snapshots ../sandbox-dashboard/.data && "
            + NETWORK_PREFLIGHT
            + "umask 077 && cat > .env && chmod 600 .env && "
        )
        if args.action == "upgrade":
            remote += ("docker compose --env-file .env -p deployment-backend -f compose.yml run --rm --no-deps "
                       "--entrypoint python dashboard-worker -m sandbox.deployment_cli._operator upgrade-check && ")
        images = ensure_stack_images("deployment-backend", commit, gh_token=env.get("GH_TOKEN"), env=env, log=print)
        _registry_login(config, env)
        credentials = resolve_web_ui_credentials(root, env=env, enforce=True)
        initial_env = _render_host_env(credentials, images, settings)
        remote += (
            "docker compose --env-file .env -p deployment-backend -f compose.yml config >/dev/null && "
            "docker compose --env-file .env -p deployment-backend -f compose.yml pull && "
            "docker compose --env-file .env -p deployment-backend -f compose.yml up -d --remove-orphans"
        )
        # Every action of this command installs the stack that holds the ledger, so it may run before the ledger exists.
        with reserve_scope("host", f"Deployment Backend {args.action}", config=config, allow_not_installed=True):
            subprocess.run(build_ssh_cmd(config, remote), input=initial_env.encode(), check=True)
        print(f"Deployment Backend {args.action} finished at {REMOTE_DIR} using pinned images for {commit[:12]}.")
        return 0
    except ReservationError as exc:
        return report_refusal(exc)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Deployment Backend installation failed: {exc}", file=sys.stderr)
        return 1
