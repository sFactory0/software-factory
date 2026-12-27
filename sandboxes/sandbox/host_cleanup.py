"""Idempotent Factory Host cleanup of the retired Core Deployment Stack (ADR 0247).

The first host CLI deployment or upgrade after the Core Deployment Stack removal stops and removes its Compose
project, containers, and API/worker images, removes the `deploy.` and `/deployment-api` Caddy routes through the
validated ingress apply, and deletes `/opt/deployment-backend` without taking a backup. `/opt/factory-reservations`
is never touched, and a host without the old stack changes nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
import os
from pathlib import Path
import shlex
import subprocess
import sys
from typing import TYPE_CHECKING

from sandbox.config import parse_env_file, resolve_factory_root

if TYPE_CHECKING:
    from sandbox.infra_deploy import VpsSshConfig

LEGACY_DEPLOYMENT_DIR = "/opt/deployment-backend"
LEGACY_PROJECT = "deployment-backend"
LEGACY_ROUTES = ("conf/apps/dashboard-deployer.caddy", "conf/apps/deploy.caddy")
HOST_API_ROUTE = "conf/apps/factory-host-api.caddy"
IMAGE_FILTER = "software-factory-deployment-backend"


def _secrets_store_upstream(root_env: Mapping[str, str]) -> str | None:
    for raw in (os.environ.get("SECRETS_STORE_UPSTREAM"), root_env.get("SECRETS_STORE_UPSTREAM")):
        if raw and raw.strip():
            return raw.strip()
    return None


def _inspect_script() -> str:
    routes = " ".join(shlex.quote(route) for route in LEGACY_ROUTES)
    image_pattern = shlex.quote(f"{IMAGE_FILTER}(-api|-worker)?:")
    return (
        "set -euo pipefail; "
        f"dir=0; if [ -e {shlex.quote(LEGACY_DEPLOYMENT_DIR)} ]; then dir=1; fi; echo \"DIR=$dir\"; "
        f"containers=$(docker ps -aq --filter label=com.docker.compose.project={shlex.quote(LEGACY_PROJECT)}); "
        "if [ -n \"$containers\" ]; then echo CONTAINERS=1; else echo CONTAINERS=0; fi; "
        "image_rows=$(docker image ls --format '{{.Repository}}:{{.Tag}}'); "
        f"if printf '%s\\n' \"$image_rows\" | grep -Eq {image_pattern}; then "
        "echo IMAGES=1; else echo IMAGES=0; fi; "
        f"for route in {routes}; do "
        "if [ -f \"/opt/caddy/$route\" ]; then echo \"ROUTE=$route\"; fi; done; "
        "if [ -f '/opt/caddy/conf/apps/factory-host-api.caddy' ] && "
        "grep -q '/deployment-api' /opt/caddy/conf/apps/factory-host-api.caddy; then "
        "echo HOST_API_DEPLOYMENT=1; else echo HOST_API_DEPLOYMENT=0; fi"
    )


def _cleanup_script() -> str:
    root = shlex.quote(LEGACY_DEPLOYMENT_DIR)
    project = shlex.quote(LEGACY_PROJECT)
    image_pattern = shlex.quote(f"{IMAGE_FILTER}(-api|-worker)?:")
    return (
        "set -euo pipefail; "
        f"root={root}; project={project}; "
        "had_dir=0; if [ -e \"$root\" ]; then had_dir=1; fi; "
        "ids=$(docker ps -aq --filter \"label=com.docker.compose.project=$project\"); "
        "extra=$(docker ps -aq --filter \"name=^${project}-\"); "
        "had_containers=0; if [ -n \"$ids$extra\" ]; then had_containers=1; fi; "
        "image_rows=$(docker image ls --format '{{.Repository}}:{{.Tag}}'); "
        f"images=$(printf '%s\\n' \"$image_rows\" | grep -E {image_pattern} || true); "
        "had_images=0; if [ -n \"$images\" ]; then had_images=1; fi; "
        "if [ -f \"$root/compose.yml\" ]; then "
        "if [ -f \"$root/.env\" ]; then "
        "docker compose --project-directory \"$root\" --env-file \"$root/.env\" -p \"$project\" "
        "-f \"$root/compose.yml\" down --remove-orphans --rmi all >/dev/null; "
        "else "
        "docker compose --project-directory \"$root\" -p \"$project\" -f \"$root/compose.yml\" "
        "down --remove-orphans --rmi all >/dev/null; "
        "fi; fi; "
        # Compose down already removes its containers, service images and network; re-query before removing
        # anything else so snapshots taken before down do not fail on already-removed resources.
        "left_ids=$(docker ps -aq --filter \"label=com.docker.compose.project=$project\"); "
        "left_extra=$(docker ps -aq --filter \"name=^${project}-\"); "
        "if [ -n \"$left_extra\" ]; then "
        "left_ids=$(printf '%s\\n%s\\n' \"$left_ids\" \"$left_extra\" | sed '/^$/d' | sort -u); "
        "fi; "
        "if [ -n \"$left_ids\" ]; then "
        "if ! docker rm -f $left_ids >/dev/null; then "
        "remain_ids=$(docker ps -aq --filter \"label=com.docker.compose.project=$project\"); "
        "remain_extra=$(docker ps -aq --filter \"name=^${project}-\"); "
        "if [ -n \"$remain_ids$remain_extra\" ]; then "
        "echo \"deployment-backend containers remain\" >&2; exit 1; fi; "
        "fi; fi; "
        "image_rows=$(docker image ls --format '{{.Repository}}:{{.Tag}}'); "
        f"left_images=$(printf '%s\\n' \"$image_rows\" | grep -E {image_pattern} || true); "
        "if [ -n \"$left_images\" ]; then "
        "printf '%s\\n' \"$left_images\" | while IFS= read -r image; do "
        "[ -n \"$image\" ] || continue; "
        "if ! docker image rm -f \"$image\" >/dev/null; then "
        "image_rows=$(docker image ls --format '{{.Repository}}:{{.Tag}}'); "
        "if printf '%s\\n' \"$image_rows\" | grep -Fxq \"$image\"; then "
        "echo \"failed to remove deployment-backend image $image\" >&2; exit 1; fi; "
        "fi; done; "
        "fi; "
        "networks=$(docker network ls --format '{{.Name}}'); "
        "if printf '%s\\n' \"$networks\" | grep -qx \"${project}-private\"; then "
        "if ! docker network rm \"${project}-private\" >/dev/null; then "
        "networks=$(docker network ls --format '{{.Name}}'); "
        "if printf '%s\\n' \"$networks\" | grep -qx \"${project}-private\"; then "
        "echo \"failed to remove deployment-backend network\" >&2; exit 1; fi; "
        "fi; fi; "
        "if [ -e \"$root\" ]; then rm -rf -- \"$root\"; fi; "
        "if [ \"$had_dir\" = 1 ] && [ -e \"$root\" ]; then echo \"deployment-backend directory remains\" >&2; exit 1; fi; "
        "left=$(docker ps -aq --filter \"label=com.docker.compose.project=$project\"); "
        "left_extra=$(docker ps -aq --filter \"name=^${project}-\"); "
        "if [ -n \"$left$left_extra\" ]; then echo \"deployment-backend containers remain\" >&2; exit 1; fi; "
        "image_rows=$(docker image ls --format '{{.Repository}}:{{.Tag}}'); "
        f"left_images=$(printf '%s\\n' \"$image_rows\" | grep -E {image_pattern} || true); "
        "if [ -n \"$left_images\" ]; then echo \"deployment-backend images remain\" >&2; exit 1; fi; "
        "networks=$(docker network ls --format '{{.Name}}'); "
        "if printf '%s\\n' \"$networks\" | grep -qx \"${project}-private\"; then "
        "echo \"deployment-backend network remains\" >&2; exit 1; fi; "
        "if [ \"$had_containers\" = 1 ]; then echo REMOVED_CONTAINERS=1; else echo REMOVED_CONTAINERS=0; fi; "
        "if [ \"$had_images\" = 1 ]; then echo REMOVED_IMAGES=1; else echo REMOVED_IMAGES=0; fi; "
        "if [ \"$had_dir\" = 1 ]; then echo REMOVED_DIR=1; else echo REMOVED_DIR=0; fi"
    )


def _parse_output(text: str) -> dict[str, object]:
    flags: dict[str, object] = {"routes": []}
    for line in (text or "").splitlines():
        if line.startswith("ROUTE="):
            flags["routes"].append(line.split("=", 1)[1].strip())
        elif "=" in line:
            key, value = line.split("=", 1)
            flags[key.strip()] = value.strip() == "1"
    return flags


def _ssh(
    vps_config: "VpsSshConfig", script: str, *, timeout: int,
    runner: Callable[..., subprocess.CompletedProcess],
) -> str:
    from sandbox.infra_deploy import build_ssh_cmd

    result = runner(build_ssh_cmd(vps_config, script), capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[-300:]
        raise RuntimeError(f"Factory Host cleanup command failed: {detail or result.returncode}")
    return result.stdout or ""


def cleanup_legacy_deployment_stack(
    vps_config: "VpsSshConfig",
    *,
    factory_root: Path | None = None,
    dotenv: dict[str, str] | None = None,
    log_cb: Callable[[str], None] | None = None,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    apply_fn: Callable[..., object] | None = None,
) -> bool:
    """Removes the old Core Deployment Stack on the Factory Host if present; returns whether anything changed."""
    root = factory_root or resolve_factory_root()
    env_map = dotenv if dotenv is not None else (
        parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    )
    state = _parse_output(_ssh(vps_config, _inspect_script(), timeout=60, runner=runner))
    stack_present = bool(state.get("DIR") or state.get("CONTAINERS") or state.get("IMAGES"))
    routes = list(state.get("routes") or [])
    rewrite_host_api = bool(state.get("HOST_API_DEPLOYMENT"))
    if not stack_present and not routes and not rewrite_host_api:
        return False
    emit = log_cb or (lambda line: print(line, file=sys.stderr))
    if routes or rewrite_host_api:
        from sandbox.host_ingress import apply_configuration

        base = (env_map.get("APPS_BASE_DOMAIN") or os.environ.get("APPS_BASE_DOMAIN") or "").strip().strip(".")
        files: dict[str, str] = {}
        if rewrite_host_api:
            if not base:
                raise RuntimeError("Set APPS_BASE_DOMAIN before rewriting the Factory Host API route.")
            from sandbox.host_api import render_host_api_route, resolve_host_api_origin

            origin = resolve_host_api_origin(base, dotenv=env_map)
            files[HOST_API_ROUTE] = render_host_api_route(
                origin,
                factory_upstream=(env_map.get("SANDBOX_DASHBOARD_UPSTREAM") or None),
                secrets_store_upstream=_secrets_store_upstream(env_map),
                base_domain=base,
            )
        result = (apply_fn or apply_configuration)(
            vps_config, files, delete=routes, offline=True,
        )
        if not getattr(result, "success", False):
            raise RuntimeError(f"Host Ingress Proxy cleanup failed: {getattr(result, 'message', result)}")
        for route in routes:
            emit(f"Removed retired Caddy route /opt/caddy/{route}.")
        if rewrite_host_api:
            emit(f"Rewrote /opt/caddy/{HOST_API_ROUTE} without /deployment-api.")
    if stack_present:
        output = _ssh(vps_config, _cleanup_script(), timeout=300, runner=runner)
        removed = _parse_output(output)
        if removed.get("REMOVED_CONTAINERS"):
            emit("Stopped and removed the deployment-backend Compose project containers.")
        if removed.get("REMOVED_IMAGES"):
            emit("Removed the old deployment-backend API and worker images.")
        if removed.get("REMOVED_DIR"):
            emit(f"Deleted {LEGACY_DEPLOYMENT_DIR} (no backup was taken).")
    return True
