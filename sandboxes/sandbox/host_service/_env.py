"""Runtime environment for a Factory Backend host service release (ADR 0248)."""

from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path
from typing import Any

from sandbox._dashboard_env import (
    PREVIEW_DASHBOARD_ORIGIN,
    build_factory_backend_remote_env,
    build_staging_remote_env,
)
from sandbox.app_deploy._config import serialize_dotenv
from sandbox.backend_addresses import (
    host_service_bind_address,
    host_service_origin,
    host_service_port,
    host_service_role,
)

from ._paths import HostServiceLayout, release_id
from ._tools import HOST_SERVICE_ENV, TOOLS_DIR_ENV, tools_dir

HOST_SERVICE_CONTAINER_KEYS: frozenset[str] = frozenset(
    {
        "COMPOSE_PROFILES",
        "DASHBOARD_COMPOSE_PROJECT",
        "DASHBOARD_CONTAINER_NAME",
        "DASHBOARD_WEB_IMAGE",
        "FACTORY_BACKEND_CONTAINER_NAME",
        "FACTORY_BACKEND_IMAGE",
        "FACTORY_COMPOSE_BUILD_FILE",
        "FACTORY_COMPOSE_FILE",
        "RESOURCES_WEB_IMAGE",
        "T3_HOST_IMAGE",
        "T3_HOST_STATE_DIR",
    }
)


def _value(values: Mapping[str, str], name: str, default: str = "") -> str:
    return (os.environ.get(name) or values.get(name) or default).strip()


def build_host_service_env(
    root: Path,
    env_map: Mapping[str, str],
    *,
    role: str,
    version: str,
    commit: str,
    base_domain: str,
    username: str,
    password: str,
    layout: HostServiceLayout | None = None,
) -> dict[str, str]:
    """Build the release ``.env`` from the shared stack env builder and the host-service overrides."""
    clean_role = host_service_role(role)
    layout = layout or HostServiceLayout.from_values(env_map)
    clean_commit = commit.strip().lower()
    if len(clean_commit) != 40 or any(ch not in "0123456789abcdef" for ch in clean_commit):
        raise ValueError("A host-service release needs a full 40-character lowercase commit.")
    values = dict(env_map)
    if username:
        values.setdefault("WEB_UI_USERNAME", username)
    if password:
        values.setdefault("WEB_UI_PASSWORD", password)
    bind_host = host_service_bind_address(values)
    port = host_service_port(clean_role, values)
    origin = host_service_origin(clean_role, values)
    if clean_role == "live":
        env = build_factory_backend_remote_env(
            root,
            values,
            base_domain=base_domain,
            control_plane_url=origin,
            username=username,
            password=password,
            dashboard_commit=clean_commit,
            full_commit=clean_commit,
            image_vars=None,
        )
    else:
        env = build_staging_remote_env(
            root,
            values,
            base_domain=base_domain,
            username=username,
            password=password,
            dashboard_commit=clean_commit,
            full_commit=clean_commit,
            image_vars=None,
        )
    for key in HOST_SERVICE_CONTAINER_KEYS:
        env.pop(key, None)
    data_dir = layout.data_dir(clean_role)
    release_dir = layout.release_dir(clean_role, release_id(version, clean_commit))
    env.update(
        {
            "APPS_BASE_DOMAIN": base_domain,
            "FACTORY_BACKEND_LOCAL": "1",
            "FACTORY_MAINTENANCE_TRACKING": "1",
            "FACTORY_INSTANCE_ROLE": clean_role,
            "FACTORY_DATA_DIR": data_dir,
            "FACTORY_STATE_DB_PATH": f"{data_dir}/factory.db",
            "FACTORY_BACKEND_HOST": bind_host,
            "FACTORY_BACKEND_PORT": str(port),
            "SANDBOX_CONTROL_PLANE_URL": origin,
            "T3_HOST_BASE_DIR": _value(values, "T3_HOST_BASE_DIR", layout.t3_base_dir(clean_role)),
            "SOFTWARE_FACTORY_COMMIT": clean_commit,
            "SOFTWARE_FACTORY_COMMIT_SHORT": clean_commit[:7],
            "SOFTWARE_FACTORY_REF": f"official-release/{version}",
            "SOFTWARE_FACTORY_DIRTY": "0",
            HOST_SERVICE_ENV: "1",
            TOOLS_DIR_ENV: tools_dir(release_dir),
            # Keep the pinned provider CLIs from replacing themselves at runtime (sandboxes/Dockerfile parity).
            "AGY_CLI_DISABLE_AUTO_UPDATE": "1",
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
        }
    )
    if clean_role == "live":
        env["FACTORY_PUBLIC_URL"] = _value(values, "FACTORY_PUBLIC_URL", f"https://{base_domain}")
        env["T3_HOST_PUBLIC_URL"] = _value(values, "T3_HOST_PUBLIC_URL", f"https://t3.{base_domain}")
    else:
        env["FACTORY_PUBLIC_URL"] = str(env.get("FACTORY_PUBLIC_URL") or PREVIEW_DASHBOARD_ORIGIN)
        env["T3_HOST_PUBLIC_URL"] = _value(values, "T3_HOST_PUBLIC_URL", "")
    return env


def render_env_text(root: Path, env_map: Mapping[str, str], **kwargs: Any) -> str:
    return serialize_dotenv(build_host_service_env(root, env_map, **kwargs))


__all__ = [
    "HOST_SERVICE_CONTAINER_KEYS",
    "build_host_service_env",
    "render_env_text",
]
