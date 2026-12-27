"""Factory Backend host-service packaging, Official Release install/rollback, and invocation (ADR 0248)."""

from ._invoke import ROLE_ENV, installed_module_command, service_role
from ._paths import (
    DEFAULT_SERVICE_ROOT,
    DEFAULT_UNIT_DIR,
    DATA_DIRS,
    HOST_SERVICE_ROLES,
    HostServiceLayout,
    service_root,
)
from ._render import TEMPLATE_PATH, render_unit
from ._transport import HostServiceError, SshHost

__all__ = [
    "DATA_DIRS",
    "DEFAULT_SERVICE_ROOT",
    "DEFAULT_UNIT_DIR",
    "HOST_SERVICE_ROLES",
    "HostServiceError",
    "HostServiceLayout",
    "ROLE_ENV",
    "SshHost",
    "TEMPLATE_PATH",
    "installed_module_command",
    "render_unit",
    "service_role",
    "service_root",
]
