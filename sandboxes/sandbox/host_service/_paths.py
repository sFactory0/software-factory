"""Declared paths and roles for the Factory Backend host service (ADR 0248)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import os
from pathlib import Path
import re
from typing import Any

from sandbox.backend_addresses import HOST_SERVICE_ROLES, host_service_role
from sandbox.factory_reservations._scopes import PREVIEW_DATA_DIR, PRODUCTION_DATA_DIR

SERVICE_ROOT_ENV = "FACTORY_HOST_SERVICE_ROOT"
DEFAULT_SERVICE_ROOT = "/opt/factory-backend"
DEFAULT_UNIT_DIR = "/etc/systemd/system"
ROLE_LABELS: dict[str, str] = {"live": "Production Factory", "staging": "Preview Factory"}
DATA_DIRS: dict[str, str] = {"live": PRODUCTION_DATA_DIR, "staging": PREVIEW_DATA_DIR}
T3_BASE_DIRS: dict[str, str] = {
    "live": "/opt/t3-host/state",
    "staging": "/opt/factory-staging/.t3-host",
}
_RELEASE_ID_RE = re.compile(r"[^A-Za-z0-9._-]+")


def service_root(values: Mapping[str, str] | None = None) -> str:
    """The host-service root, defaulting to ``/opt/factory-backend``."""
    raw = (os.environ.get(SERVICE_ROOT_ENV) or (values or {}).get(SERVICE_ROOT_ENV) or DEFAULT_SERVICE_ROOT).strip()
    path = Path(raw)
    if not path.is_absolute() or raw in {"/", "//"}:
        raise ValueError(f"{SERVICE_ROOT_ENV} must be an absolute non-root path; got {raw!r}.")
    return raw.rstrip("/")


def release_id(version: str, commit: str) -> str:
    """A filesystem-safe release directory name for one Official Release."""
    raw = f"{str(version).strip()}-{str(commit).strip()[:12]}"
    clean = _RELEASE_ID_RE.sub("_", raw).strip("._")
    if not clean:
        raise ValueError("A host-service release needs a non-empty version and commit.")
    return clean


@dataclass(frozen=True)
class HostServiceLayout:
    root: str = DEFAULT_SERVICE_ROOT
    unit_dir: str = DEFAULT_UNIT_DIR

    @classmethod
    def from_values(cls, values: Mapping[str, str] | None = None, *, unit_dir: str | None = None) -> "HostServiceLayout":
        return cls(root=service_root(values), unit_dir=unit_dir or DEFAULT_UNIT_DIR)

    def role_dir(self, role: str) -> str:
        clean = host_service_role(role)
        return f"{self.root}/{clean}"

    def releases_dir(self, role: str) -> str:
        return f"{self.role_dir(role)}/releases"

    def release_dir(self, role: str, release: str) -> str:
        return f"{self.releases_dir(role)}/{release}"

    def current_link(self, role: str) -> str:
        return f"{self.role_dir(role)}/current"

    def state_path(self, role: str) -> str:
        return f"{self.role_dir(role)}/state.json"

    def cutover_state_path(self, role: str) -> str:
        return f"{self.role_dir(role)}/cutover.json"

    def unit_name(self, role: str) -> str:
        return f"factory-backend-{host_service_role(role)}.service"

    def unit_path(self, role: str) -> str:
        return f"{self.unit_dir}/{self.unit_name(role)}"

    def data_dir(self, role: str) -> str:
        return DATA_DIRS[host_service_role(role)]

    def t3_base_dir(self, role: str) -> str:
        return T3_BASE_DIRS[host_service_role(role)]


def is_under(path: str | Path, parent: str | Path) -> bool:
    """Whether ``path`` is ``parent`` or one of its descendants, after lexical normalization."""
    candidate = Path(os.path.normpath(os.fspath(path)))
    root = Path(os.path.normpath(os.fspath(parent)))
    return candidate == root or root in candidate.parents


def assert_not_data_path(path: str | Path, layout: HostServiceLayout, role: str) -> None:
    """Refuse any host-service mutation inside a Factory data directory (ADR 0248)."""
    data_dir = layout.data_dir(role)
    if is_under(path, data_dir):
        raise ValueError(f"Refusing a host-service write inside the {role} data directory: {path}")


def ensure_role(role: str) -> str:
    return host_service_role(role)


__all__ = [
    "DATA_DIRS",
    "DEFAULT_SERVICE_ROOT",
    "DEFAULT_UNIT_DIR",
    "HOST_SERVICE_ROLES",
    "HostServiceLayout",
    "ROLE_LABELS",
    "SERVICE_ROOT_ENV",
    "T3_BASE_DIRS",
    "assert_not_data_path",
    "ensure_role",
    "is_under",
    "release_id",
    "service_root",
]
