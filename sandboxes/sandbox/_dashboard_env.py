"""Shared Factory Host stack targets, environment synchronization, and metadata helpers."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shlex
import sys
from typing import Callable, Mapping

from sandbox.caddy_wildcard import DEFAULT_FACTORY_BACKEND_UPSTREAM
from sandbox.config import collect_control_plane_secrets_dict, resolve_factory_root
from sandbox.deployments._ghcr import resolve_or_build_stack_images
from sandbox.factory_instance import PREVIEW_DATA_DIR, PRODUCTION_DATA_DIR, require_preview_identity
from sandbox.infra_deploy import VpsSshConfig, build_ssh_cmd
from sandbox.provenance import resolve_host_software_factory_provenance
from sandbox.source_transfer import stream_source_archive

DEFAULT_DASHBOARD_REMOTE_DIR = "/opt/sandbox-dashboard"
DEFAULT_FACTORY_BACKEND_CONTAINER = "factory-backend"
DEFAULT_DASHBOARD_COMPOSE_PROJECT = "sandbox-dashboard"
DEFAULT_INTERNAL_CONTROL_PLANE_URL = f"http://{DEFAULT_FACTORY_BACKEND_UPSTREAM}"
DEFAULT_INTERNAL_DEPLOYMENT_BACKEND_URL = "http://deployment-backend-api:8000"
# The Factory Dashboard's Vercel project, which the Preview release (ADR 0212) and the Preview backend share by name.
PREVIEW_PROJECT_KEY = "FACTORY_DASHBOARD_VERCEL_PROJECT_ID"

DEFAULT_LEGACY_STAGING_REMOTE_DIR = "/opt/sandbox-dashboard-staging"
DEFAULT_LEGACY_STAGING_CONTAINER = "sandbox-dashboard-staging-web"
DEFAULT_LEGACY_STAGING_COMPOSE_PROJECT = "sandbox-dashboard-staging"
DEFAULT_LEGACY_STAGING_APP_SLUG = "sandbox-dashboard"

# Staging Factory: a second, isolated control-plane stack on the same Factory Host.
DEFAULT_STAGING_REMOTE_DIR = "/opt/factory-staging"
DEFAULT_STAGING_CONTAINER = "factory-staging-web"
DEFAULT_STAGING_BACKEND_CONTAINER = "factory-staging-backend"
DEFAULT_STAGING_COMPOSE_PROJECT = "factory-staging"
DEFAULT_STAGING_APP_SLUG = "factory-staging"
DEFAULT_STAGING_SUBDOMAIN = "staging"
# The Vercel alias the Preview dashboard is served from. Hobby cannot attach a custom subdomain under the App Base
# Domain (#765), so the Preview job aliases, verifies and redirects to this host. The Preview backend allows its origin
# for CORS and uses it as the origin its Agent Session login links point to.
PREVIEW_DASHBOARD_HOST = "sf-factory-preview.vercel.app"
PREVIEW_DASHBOARD_ORIGIN = f"https://{PREVIEW_DASHBOARD_HOST}"
# One Factory Host compose file serves both stacks; each stack's COMPOSE_PROFILES selects its services (issue #765).
FACTORY_STACK_COMPOSE_FILE = "docker-compose.stack.yml"
DEFAULT_STAGING_COMPOSE_FILE = FACTORY_STACK_COMPOSE_FILE
DEFAULT_STAGING_COMPOSE_BUILD_FILE = "docker-compose.build.yml"

# Runtime credentials are managed in Factory Settings. The GitHub deployment copies may seed runtime access once.
FACTORY_BACKEND_PASSTHROUGH_KEYS: tuple[str, ...] = (
    "GH_TOKEN",
    "GH_ORG_NAME",
    "DOCKERHUB_OWNER",
    "DEPLOYMENT_BACKEND_URL",
    "FACTORY_DASHBOARD_VERCEL_PROJECT_ID",
    "FACTORY_DEPLOYER_VERCEL_PROJECT_ID",
    "FACTORY_DEPLOYMENT_CHANNEL",
    "FACTORY_RELEASE_MANIFEST_URL",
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
    label="Factory Backend host stack",
    folder_name="dashboard",
    remote_dir=DEFAULT_DASHBOARD_REMOTE_DIR,
    container_name=DEFAULT_FACTORY_BACKEND_CONTAINER,
    compose_project=DEFAULT_DASHBOARD_COMPOSE_PROJECT,
    upstream=DEFAULT_FACTORY_BACKEND_UPSTREAM,
)

STAGING_TARGET = VpsWebStackTarget(
    label="Staging Factory",
    folder_name="dashboard",
    remote_dir=DEFAULT_STAGING_REMOTE_DIR,
    container_name=DEFAULT_STAGING_CONTAINER,
    compose_project=DEFAULT_STAGING_COMPOSE_PROJECT,
    upstream=f"{DEFAULT_STAGING_CONTAINER}:3000",
)


def emit_log(msg: str, *, err: bool = False, log_cb: Callable[[str], None] | None = None) -> None:
    """Record a deployment message with the optional logger, then print it to stdout or stderr."""
    if log_cb:
        log_cb(msg)
    print(msg, file=sys.stderr if err else sys.stdout)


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
    """Uploads sandboxes/, scripts/, app-template/, pyproject.toml, GLOSSARY.md into .backend-src for --local-build."""
    items = ["pyproject.toml", "GLOSSARY.md", "sandboxes", "scripts", "app-template"]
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
    container_name: str | None = None,
    compose_project: str = DEFAULT_DASHBOARD_COMPOSE_PROJECT,
    dashboard_commit: str | None = None,
    extra_images: Mapping[str, str] | None = None,
    dotenv: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Builds production environment variables written to a VPS stack .env."""
    env_vars: dict[str, str] = {
        "NODE_ENV": "production",
        "PORT": "3000",
        "SANDBOX_CONTROL_PLANE_URL": control_plane_url,
        "WEB_UI_USERNAME": username,
        "WEB_UI_PASSWORD": password,
        "DASHBOARD_COMPOSE_PROJECT": compose_project,
    }
    if container_name:
        env_vars["DASHBOARD_CONTAINER_NAME"] = container_name
    if base_domain:
        env_vars["APPS_BASE_DOMAIN"] = base_domain
        from sandbox.host_api import resolve_host_api_public_url

        host_api_origin = resolve_host_api_public_url(base_domain, dotenv=dict(dotenv or {}))
        if host_api_origin:
            env_vars["FACTORY_HOST_API_ORIGIN"] = host_api_origin
            env_vars["NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN"] = host_api_origin
        env_vars["FACTORY_DASHBOARD_ORIGINS"] = ",".join(
            f"https://{prefix}{base_domain}" for prefix in ("", "deploy.", "staging.")
        )
    if dashboard_commit and dashboard_commit != "unknown":
        env_vars["NEXT_PUBLIC_DASHBOARD_COMMIT"] = dashboard_commit
        env_vars["FACTORY_RELEASE_COMMIT"] = dashboard_commit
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
        compose_project=DEFAULT_DASHBOARD_COMPOSE_PROJECT,
        dashboard_commit=dashboard_commit,
        extra_images=image_vars,
        dotenv=env_map,
    )
    env_vars["FACTORY_BACKEND_CONTAINER_NAME"] = DEFAULT_FACTORY_BACKEND_CONTAINER
    # Explicit identity: the Production Factory's role, its data directory, and its profile in the shared stack file.
    env_vars.update({
        "FACTORY_INSTANCE_ROLE": "live",
        "FACTORY_DATA_DIR": PRODUCTION_DATA_DIR,
        "COMPOSE_PROFILES": "live",
    })
    # The Live Factory host stack no longer runs a Factory Dashboard web fallback.
    env_vars.pop("DASHBOARD_WEB_IMAGE", None)
    env_vars.pop("DASHBOARD_CONTAINER_NAME", None)

    from sandbox.release_channel import official_release_mode

    official = official_release_mode(env_map)
    collected = collect_control_plane_secrets_dict(repo_root=root, env=dict(env_map))
    for key in FACTORY_BACKEND_PASSTHROUGH_KEYS:
        if official and key in ("GH_TOKEN", "GH_ORG_NAME", "DOCKERHUB_OWNER"):
            continue
        val = (env_map.get(key) or collected.get(key) or os.environ.get(key) or "").strip()
        if val:
            env_vars[key] = val

    # ADR 0200: the apex is the Vercel dashboard, not the Factory Backend. Sandboxes launched from the
    # host callback the host API origin; staging overrides this with its own host-served origin below.
    env_vars.setdefault(
        "MODAL_SANDBOX_ENDPOINT_URL",
        env_vars.get("FACTORY_HOST_API_ORIGIN") or f"https://api.{base_domain}",
    )
    prov = resolve_host_software_factory_provenance(root)
    resolved_full = (full_commit or prov.get("SOFTWARE_FACTORY_COMMIT") or "").strip()
    if resolved_full and resolved_full != "unknown":
        env_vars["SOFTWARE_FACTORY_COMMIT"] = resolved_full
        env_vars["SOFTWARE_FACTORY_COMMIT_SHORT"] = resolved_full[:7]
    for prov_key in ("SOFTWARE_FACTORY_REF", "SOFTWARE_FACTORY_DIRTY"):
        if prov.get(prov_key):
            env_vars[prov_key] = prov[prov_key]
    return env_vars


def build_staging_remote_env(
    root: Path,
    env_map: Mapping[str, str],
    *,
    base_domain: str,
    username: str,
    password: str,
    dashboard_commit: str | None,
    full_commit: str | None = None,
    image_vars: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Builds /opt/factory-staging/.env: an isolated Staging Factory stack on the same host."""
    control_plane_url = f"http://{DEFAULT_STAGING_BACKEND_CONTAINER}:8000"
    env_vars = build_dashboard_remote_env(
        control_plane_url=control_plane_url,
        username=username,
        password=password,
        base_domain=base_domain,
        container_name=DEFAULT_STAGING_CONTAINER,
        compose_project=DEFAULT_STAGING_COMPOSE_PROJECT,
        dashboard_commit=dashboard_commit,
        extra_images=image_vars,
        dotenv=env_map,
    )
    # The Staging Factory is host-served; it must not send browser bulk traffic to the Live host API.
    env_vars["FACTORY_HOST_API_ORIGIN"] = ""
    env_vars["NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN"] = ""
    env_vars["FACTORY_DASHBOARD_ORIGINS"] = ",".join(
        (f"https://{DEFAULT_STAGING_SUBDOMAIN}.{base_domain}", PREVIEW_DASHBOARD_ORIGIN)
    )
    env_vars["FACTORY_PUBLIC_URL"] = PREVIEW_DASHBOARD_ORIGIN
    env_vars.update(
        {
            "FACTORY_INSTANCE_ROLE": "staging",
            "FACTORY_BACKEND_CONTAINER_NAME": DEFAULT_STAGING_BACKEND_CONTAINER,
            "FACTORY_COMPOSE_FILE": DEFAULT_STAGING_COMPOSE_FILE,
            "FACTORY_COMPOSE_BUILD_FILE": DEFAULT_STAGING_COMPOSE_BUILD_FILE,
            "FACTORY_DATA_DIR": PREVIEW_DATA_DIR,
            "COMPOSE_PROFILES": "staging",
            # The Factory Host's T3 server belongs to the Live Factory; staging keeps an empty local directory.
            "T3_HOST_STATE_DIR": f"{DEFAULT_STAGING_REMOTE_DIR}/.t3-host",
            "T3_HOST_PUBLIC_URL": "",
            "MODAL_SANDBOX_ENDPOINT_URL": f"https://{DEFAULT_STAGING_SUBDOMAIN}.{base_domain}",
        }
    )
    from sandbox.release_channel import official_release_mode

    official = official_release_mode(env_map)
    collected = collect_control_plane_secrets_dict(repo_root=root, env=dict(env_map))
    # Staging must never reach the Live Deployment Backend or inherit its credentials.
    for key in ("GH_TOKEN", "GH_ORG_NAME", "DOCKERHUB_OWNER"):
        if official:
            continue
        val = (env_map.get(key) or collected.get(key) or os.environ.get(key) or "").strip()
        if val:
            env_vars[key] = val
    # The Preview release reads its Vercel project from this backend's environment (ADR 0212). Never a default id.
    project_id = (
        env_map.get(PREVIEW_PROJECT_KEY)
        or collected.get(PREVIEW_PROJECT_KEY)
        or os.environ.get(PREVIEW_PROJECT_KEY)
        or ""
    ).strip()
    if not project_id:
        raise ValueError(
            f"Missing {PREVIEW_PROJECT_KEY}: the Preview Factory needs the Factory Dashboard Vercel project id "
            "before its backend deploy. Set it in the Preview Factory configuration."
        )
    env_vars[PREVIEW_PROJECT_KEY] = project_id

    prov = resolve_host_software_factory_provenance(root)
    resolved_full = (full_commit or prov.get("SOFTWARE_FACTORY_COMMIT") or "").strip()
    if resolved_full and resolved_full != "unknown":
        env_vars["SOFTWARE_FACTORY_COMMIT"] = resolved_full
        env_vars["SOFTWARE_FACTORY_COMMIT_SHORT"] = resolved_full[:7]
    for prov_key in ("SOFTWARE_FACTORY_REF", "SOFTWARE_FACTORY_DIRTY"):
        if prov.get(prov_key):
            env_vars[prov_key] = prov[prov_key]
    # Refuse to write a Preview .env that does not declare the Preview role and its own data directory (ADR 0212).
    require_preview_identity(env_vars)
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
    """Discovers a local Next.js stack directory containing deploy.sh and the Factory Host stack file."""
    current = (start_path or Path(__file__)).resolve()
    if start_path is not None:
        source = current / folder_name
        if source.is_dir() and (source / "deploy.sh").is_file() and (source / FACTORY_STACK_COMPOSE_FILE).is_file():
            return source
        raise FileNotFoundError(f"Missing {folder_name} deployment sources in selected checkout: {current}")
    candidates = [
        resolve_factory_root() / folder_name,
        current.parent.parent / folder_name,
        current.parent.parent.parent / folder_name,
        Path.cwd() / folder_name,
    ]
    for cand in candidates:
        if cand.is_dir() and (cand / "deploy.sh").is_file() and (cand / FACTORY_STACK_COMPOSE_FILE).is_file():
            return cand
    raise FileNotFoundError(
        f"Could not locate local '{folder_name}' directory containing deploy.sh and {FACTORY_STACK_COMPOSE_FILE}."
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
    from sandbox.release_channel import (
        official_release_mode, release_channel, release_image_vars_for, resolve_release_for_deployment,
    )

    if not local_build and official_release_mode(dict(env_map)):
        channel = release_channel(dict(env_map))
        requested = dashboard_commit.strip() if dashboard_commit and len(dashboard_commit.strip()) == 40 else None
        release = resolve_release_for_deployment(env_map, commit=requested, channel=channel)
        manifest = release.manifest
        return manifest.commit, manifest.commit, release_image_vars_for(release)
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
