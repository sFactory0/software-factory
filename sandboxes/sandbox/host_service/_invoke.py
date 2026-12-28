"""Strict-SSH commands that invoke an installed host-service release directly (ADR 0248)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import os
import shlex

from sandbox.backend_addresses import host_service_role

from ._paths import HostServiceLayout
from ._tools import DEFAULT_TOOL_PATH, tools_bin_dir, tools_node_bin_dir

ROLE_ENV = "FACTORY_HOST_SERVICE_ROLE"


def service_role(environ: Mapping[str, str] | None = None) -> str:
    """The target role for a host-service invocation; defaults to the Production Factory."""
    env = os.environ if environ is None else environ
    return host_service_role((env.get(ROLE_ENV) or "live").strip() or "live")


def installed_module_command(
    module: str,
    arguments: Sequence[str] = (),
    *,
    role: str | None = None,
    environ: Mapping[str, str] | None = None,
    layout: HostServiceLayout | None = None,
) -> str:
    """The remote shell command that runs ``python -m module`` inside the installed release.

    The release's ``.env`` is loaded into that host process only by ``sandbox.host_service._runtime``;
    no credential appears on the command line or is copied to the calling sandbox.
    """
    clean_role = host_service_role(role) if role else service_role(environ)
    target = layout or HostServiceLayout.from_values(environ)
    current = target.current_link(clean_role)
    python_path = f"{current}/.venv/bin/python"
    env_file = f"{current}/.env"
    sandboxes = f"{current}/sandboxes"
    tools_bin = tools_bin_dir(current)
    node_bin = tools_node_bin_dir(current)
    message = (
        f"Factory Backend host service is not installed for {clean_role} at {current}; "
        f"run modal-sandbox host-service install --role {clean_role}."
    )
    argv = " ".join(shlex.quote(str(part)) for part in arguments)
    suffix = f"-- {argv}" if argv else ""
    return (
        "set -euo pipefail; "
        f"python={shlex.quote(python_path)}; "
        f"tools_bin={shlex.quote(tools_bin)}; node_bin={shlex.quote(node_bin)}; "
        f"if [ ! -x \"$python\" ]; then printf '%s\\n' {shlex.quote(message)} >&2; exit 127; fi; "
        f"export PATH=\"$tools_bin:$node_bin:${{PATH:-{DEFAULT_TOOL_PATH}}}\"; "
        f"export PYTHONPATH={shlex.quote(sandboxes)}:{shlex.quote(current)}"
        "${PYTHONPATH:+:$PYTHONPATH}; "
        f"exec \"$python\" -m sandbox.host_service._runtime "
        f"--env-file {shlex.quote(env_file)} --module {shlex.quote(module)}"
        + (f" {suffix}" if suffix else "")
    )


__all__ = ["ROLE_ENV", "installed_module_command", "service_role"]
