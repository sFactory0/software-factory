"""Shared VPS staging, env synchronization, and metadata helpers for dashboard stacks."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shlex
import subprocess
import sys
from typing import Callable, Mapping

from sandbox.app_deploy._caddy import remove_app_caddy_route
from sandbox.caddy_wildcard import (
    DEFAULT_DASHBOARD_WEB_UPSTREAM,
    DEFAULT_FACTORY_BACKEND_UPSTREAM,
)
from sandbox.config import collect_control_plane_secrets_dict, resolve_factory_root
from sandbox.deployments._ghcr import resolve_or_build_stack_images
from sandbox.infra_deploy import VpsSshConfig, build_ssh_cmd
from sandbox.provenance import resolve_host_software_factory_provenance
from sandbox.source_transfer import stream_source_archive

DEFAULT_DASHBOARD_REMOTE_DIR = "/opt/sandbox-dashboard"
DEFAULT_DASHBOARD_CONTAINER = "sandbox-dashboard-web"
DEFAULT_FACTORY_BACKEND_CONTAINER = "factory-backend"
DEFAULT_DASHBOARD_COMPOSE_PROJECT = "sandbox-dashboard"
DEFAULT_INTERNAL_CONTROL_PLANE_URL = f"http://{DEFAULT_FACTORY_BACKEND_UPSTREAM}"

DEFAULT_LEGACY_STAGING_REMOTE_DIR = "/opt/sandbox-dashboard-staging"
DEFAULT_LEGACY_STAGING_CONTAINER = "sandbox-dashboard-staging-web"
DEFAULT_LEGACY_STAGING_COMPOSE_PROJECT = "sandbox-dashboard-staging"
DEFAULT_LEGACY_STAGING_APP_SLUG = "sandbox-dashboard"

DEFAULT_DEPLOYER_REMOTE_DIR = "/opt/dashboard-deployer"
DEFAULT_DEPLOYER_APP_SLUG = "dashboard-deployer"
DEFAULT_DEPLOYER_SUBDOMAIN = "deploy"
DEFAULT_DEPLOYER_CONTAINER = "dashboard-deployer-web"
DEFAULT_DEPLOYER_COMPOSE_PROJECT = "dashboard-deployer"
DEFAULT_DEPLOYER_UPSTREAM = "dashboard-deployer-web:3000"

FACTORY_BACKEND_PASSTHROUGH_KEYS: tuple[str, ...] = (
    "GH_TOKEN",
    "GH_ORG_NAME",
    "GHCR_OWNER",
    "GHCR_REPO",
    "GHCR_TOKEN",
    "GHCR_USERNAME",
    "AGE_PRIVATE_KEY",
    "SOPS_AGE_KEY",
    "CLOUDFLARE_TUNNEL_TOKEN",
    "CLOUDFLARE_DNS_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_PAGES_PROJECT",
    "CLOUDFLARE_PAGES_BRANCH",
    "SSH_AUTHORIZED_KEY",
    "MODAL_SANDBOX_TUNNEL_DOMAIN",
    "OPENCODE_GO_API_KEY",
    "ANTIGRAVITY_CLIENT_ID",
    "ANTIGRAVITY_CLIENT_SECRET",
    "ANTIGRAVITY_TOKENS",
    "MODAL_TOKENS",
    "MODAL_TOKEN_ID",
    "MODAL_TOKEN_SECRET",
    "MODAL_PROFILE",
    "MODAL_ENVIRONMENT",
    "CODEX_STATUS_SECRET",
    "CODEX_PROFILE_VOLUME_PREFIX",
    "MODAL_SANDBOX_ENDPOINT_URL",
    "RESOURCE_PLANE_DOMAIN",
    "RESOURCE_PLANE_ADMIN_TOKEN",
    "DB_HOST_DOMAIN",
    "DB_HOST_ADMIN_TOKEN",
    "DEPLOYMENT_BACKEND_URL",
    "DEFAULT_TIMEZONE",
    "DEFAULT_GIT_NAME",
    "DEFAULT_GIT_EMAIL",
)


@dataclass(frozen=True)
class VpsWebStackTarget:
    """VPS deployment target metadata for a Next.js factory stack."""

    label: str
    folder_name: str
    remote_dir: str
    container_name: str
    compose_project: str
    upstream: str


DASHBOARD_TARGET = VpsWebStackTarget(
    label="Factory Dashboard",
    folder_name="dashboard",
    remote_dir=DEFAULT_DASHBOARD_REMOTE_DIR,
    container_name=DEFAULT_DASHBOARD_CONTAINER,
    compose_project=DEFAULT_DASHBOARD_COMPOSE_PROJECT,
    upstream=DEFAULT_DASHBOARD_WEB_UPSTREAM,
)

DEPLOYER_TARGET = VpsWebStackTarget(
    label="Deployment Dashboard",
    folder_name="dashboard-deployer",
    remote_dir=DEFAULT_DEPLOYER_REMOTE_DIR,
    container_name=DEFAULT_DEPLOYER_CONTAINER,
    compose_project=DEFAULT_DEPLOYER_COMPOSE_PROJECT,
    upstream=DEFAULT_DEPLOYER_UPSTREAM,
)


def _sync_dir_to_vps(
    config: VpsSshConfig,
    source_dir: Path,
    *,
    label: str,
    timeout: int = 180,
) -> bool:
    """Synchronizes a local Next.js workspace directory to the VPS, preserving .data SQLite state."""
    tar_cmd = [
        "tar",
        "-czf",
        "-",
        "--exclude=.git",
        "--exclude=node_modules",
        "--exclude=**/node_modules",
        "--exclude=.next",
        "--exclude=**/.next",
        "--exclude=.data",
        "--exclude=**/.data",
        "--exclude=.backend-src",
        "--exclude=**/.backend-src",
        "--exclude=.env",
        "--exclude=.env.*",
        "--exclude=.ghcr.env",
        "-C",
        str(source_dir.parent),
        source_dir.name,
    ]
    remote_extract = (
        f"mkdir -p {shlex.quote(config.remote_dir)} && "
        f"tar -xzf - -C {shlex.quote(config.remote_dir)} --strip-components=1"
    )
    ssh_cmd = build_ssh_cmd(config, remote_extract)
    try:
        stream_source_archive(tar_cmd, ssh_cmd, timeout=timeout)
        return True
    except (RuntimeError, OSError) as exc:
        print(f"❌ {label} sync to VPS failed: {exc}", file=sys.stderr)
        return False


def sync_backend_sources_to_vps(
    config: VpsSshConfig,
    factory_root: Path,
    *,
    timeout: int = 240,
) -> bool:
    """Uploads sandboxes/, app-template/, pyproject.toml, GLOSSARY.md into .backend-src for --local-build."""
    items = ["pyproject.toml", "GLOSSARY.md", "sandboxes", "app-template"]
    for item in items:
        if not (factory_root / item).exists():
            print(f"❌ Missing required backend build input '{item}' in {factory_root}", file=sys.stderr)
            return False
    tar_cmd = [
        "tar",
        "-czf",
        "-",
        "--exclude=__pycache__",
        "--exclude=*.pyc",
        "--exclude=.pytest_cache",
        "--exclude=.venv",
        "--exclude=.git",
        "--exclude=node_modules",
        "-C",
        str(factory_root),
        *items,
    ]
    backend_dir = f"{config.remote_dir}/.backend-src"
    remote_extract = f"rm -rf {shlex.quote(backend_dir)} && mkdir -p {shlex.quote(backend_dir)} && tar -xzf - -C {shlex.quote(backend_dir)}"
    ssh_cmd = build_ssh_cmd(config, remote_extract)
    try:
        stream_source_archive(tar_cmd, ssh_cmd, timeout=timeout)
        return True
    except (RuntimeError, OSError) as exc:
        print(f"❌ Backend source sync to VPS failed: {exc}", file=sys.stderr)
        return False


def build_dashboard_remote_env(
    *,
    control_plane_url: str,
    username: str,
    password: str,
    base_domain: str | None = None,
    container_name: str = DEFAULT_DASHBOARD_CONTAINER,
    compose_project: str = DEFAULT_DASHBOARD_COMPOSE_PROJECT,
    dashboard_commit: str | None = None,
    extra_images: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Builds production environment variables written to a VPS Next.js stack .env."""
    env_vars: dict[str, str] = {
        "NODE_ENV": "production",
        "PORT": "3000",
        "SANDBOX_CONTROL_PLANE_URL": control_plane_url,
        "WEB_UI_USERNAME": username,
        "WEB_UI_PASSWORD": password,
        "DASHBOARD_CONTAINER_NAME": container_name,
        "DASHBOARD_COMPOSE_PROJECT": compose_project,
    }
    if base_domain:
        env_vars["APPS_BASE_DOMAIN"] = base_domain
    if dashboard_commit and dashboard_commit != "unknown":
        env_vars["NEXT_PUBLIC_DASHBOARD_COMMIT"] = dashboard_commit
    if extra_images:
        env_vars.update(extra_images)
    return env_vars


def build_factory_backend_remote_env(
    root: Path,
    env_map: Mapping[str, str],
    *,
    base_domain: str,
    control_plane_url: str,
    username: str,
    password: str,
    dashboard_commit: str | None,
    full_commit: str | None = None,
    image_vars: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Builds the unified /opt/sandbox-dashboard/.env containing BFF + Factory Backend runtime config."""
    env_vars = build_dashboard_remote_env(
        control_plane_url=control_plane_url,
        username=username,
        password=password,
        base_domain=base_domain,
        container_name=DEFAULT_DASHBOARD_CONTAINER,
        compose_project=DEFAULT_DASHBOARD_COMPOSE_PROJECT,
        dashboard_commit=dashboard_commit,
        extra_images=image_vars,
    )
    env_vars["FACTORY_BACKEND_CONTAINER_NAME"] = DEFAULT_FACTORY_BACKEND_CONTAINER

    collected = collect_control_plane_secrets_dict(repo_root=root, env=dict(env_map))
    for key in FACTORY_BACKEND_PASSTHROUGH_KEYS:
        val = (env_map.get(key) or collected.get(key) or os.environ.get(key) or "").strip()
        if val:
            env_vars[key] = val

    env_vars.setdefault("MODAL_SANDBOX_ENDPOINT_URL", f"https://{base_domain}")
    prov = resolve_host_software_factory_provenance(root)
    resolved_full = (full_commit or prov.get("SOFTWARE_FACTORY_COMMIT") or "").strip()
    if resolved_full and resolved_full != "unknown":
        env_vars["SOFTWARE_FACTORY_COMMIT"] = resolved_full
        env_vars["SOFTWARE_FACTORY_COMMIT_SHORT"] = resolved_full[:7]
    for prov_key in ("SOFTWARE_FACTORY_REF", "SOFTWARE_FACTORY_DIRTY"):
        if prov.get(prov_key):
            env_vars[prov_key] = prov[prov_key]
    return env_vars


def resolve_dashboard_commit(
    root: Path,
    explicit_commit: str | None,
) -> tuple[str | None, str | None]:
    """Returns (commit_label, full_40_char_commit) from explicit commit or local provenance."""
    if explicit_commit and explicit_commit.strip():
        clean = explicit_commit.strip()
        return clean, (clean if len(clean) == 40 else None)
    prov = resolve_host_software_factory_provenance(root)
    short = prov.get("SOFTWARE_FACTORY_COMMIT_SHORT", "").strip()
    full = prov.get("SOFTWARE_FACTORY_COMMIT", "").strip()
    if not short or short == "unknown":
        return None, None
    dirty = prov.get("SOFTWARE_FACTORY_DIRTY") == "1"
    if dirty:
        return f"{short}*", None
    resolved_full = full if full and full != "unknown" else None
    return resolved_full or short, resolved_full


def find_compose_source_dir(folder_name: str, start_path: Path | None = None) -> Path:
    """Discovers a local Next.js stack directory containing deploy.sh and docker-compose.prod.yml."""
    current = (start_path or Path(__file__)).resolve()
    if start_path is not None:
        source = current / folder_name
        if source.is_dir() and (source / "deploy.sh").is_file() and (source / "docker-compose.prod.yml").is_file():
            return source
        raise FileNotFoundError(f"Missing {folder_name} deployment sources in selected checkout: {current}")
    candidates = [
        resolve_factory_root() / folder_name,
        current.parent.parent / folder_name,
        current.parent.parent.parent / folder_name,
        Path.cwd() / folder_name,
    ]
    for cand in candidates:
        if cand.is_dir() and (cand / "deploy.sh").is_file() and (cand / "docker-compose.prod.yml").is_file():
            return cand
    raise FileNotFoundError(
        f"Could not locate local '{folder_name}' directory containing deploy.sh and docker-compose.prod.yml."
    )


def resolve_stack_images(
    stack_key: str,
    root: Path,
    env_map: Mapping[str, str],
    dashboard_commit: str | None,
    *,
    local_build: bool,
    ensure_images_fn: Callable[..., dict[str, str]] | None,
    log: Callable[[str], None],
    enforce_pinned: bool | None = None,
) -> tuple[str | None, str | None, dict[str, str]]:
    """Resolves commit labels and GHCR image refs unless local_build is enabled."""
    commit_label, full_commit = resolve_dashboard_commit(root, dashboard_commit)
    image_vars: dict[str, str] = {}
    if not local_build:
        image_vars = resolve_or_build_stack_images(
            stack_key,  # type: ignore[arg-type]
            full_commit,
            env=env_map,
            ensure_images_fn=ensure_images_fn,
            log=log,
            fallback_commit=commit_label,
            enforce_pinned=enforce_pinned,
        )
    return commit_label, full_commit, image_vars
