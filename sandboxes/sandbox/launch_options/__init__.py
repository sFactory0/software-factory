"""Launch Options: everything a Development Sandbox can be launched with, declared once (ADR 0150).

``LAUNCH_OPTIONS`` is a table of ``LaunchOption`` entries. The command line, the launcher, the Sandbox Features and the CLI reference are derived from it; ``LaunchRequest`` and the feature models stay
explicit classes pinned to it by agreement tests. Each option also names the startup stage scripts it owns
(``shared/startup.d``, run by ``startup.sh``) and the optional image layers it adds (``shared.image``).
"""

from __future__ import annotations

from ._cli import LaunchArgumentParser, add_launch_arguments, explicit_cli_fields, launch_values
from ._config import (
    RETAINED_OPTION_NAMES,
    RETAINED_RUNTIME_FIELDS,
    SandboxLaunchConfiguration,
    SnapshotFrozenError,
    SnapshotLaunchConfigError,
    build_snapshot_launch_request,
    launch_config_from_request,
    parse_launch_configuration,
    resolve_snapshot_launch_request,
)
from ._defaults import FACTORY_REPOSITORY_TOOLING, factory_tooling_defaults
from ._docs import render_launch_options_table
from ._effects import LaunchEffects, apply_launch_options
from ._manifest import (
    DASHBOARD_MANIFEST_REL_PATH,
    DashboardControlManifest,
    LaunchOptionManifest,
    check_dashboard_manifest,
    launch_option_manifest,
    render_dashboard_manifest_json,
    write_dashboard_manifest,
)
from ._option import DashboardControl, EnvVar, LaunchOption, Tunnel, UnconditionalEffect
from ._rules import active_options, image_layers, option_error
from ._routes import router as launch_options_router
from ._stages import STARTUP_PHASES, Phase, Stage
from ._startup import check_stage_files, startup_stage_files, startup_stages
from ._table import LAUNCH_OPTIONS, MEMORY_ERROR, UNCONDITIONAL_EFFECTS
from ._validate import validate_options

__all__ = [
    "LAUNCH_OPTIONS", "UNCONDITIONAL_EFFECTS", "MEMORY_ERROR", "STARTUP_PHASES",
    "DASHBOARD_MANIFEST_REL_PATH", "RETAINED_OPTION_NAMES", "RETAINED_RUNTIME_FIELDS",
    "DashboardControl", "DashboardControlManifest", "EnvVar", "LaunchArgumentParser",
    "LaunchEffects", "LaunchOption", "Phase", "SandboxLaunchConfiguration",
    "SnapshotFrozenError", "SnapshotLaunchConfigError", "Stage",
    "Tunnel", "UnconditionalEffect", "active_options", "add_launch_arguments",
    "apply_launch_options", "build_snapshot_launch_request", "check_dashboard_manifest",
    "check_stage_files", "explicit_cli_fields", "image_layers",
    "launch_config_from_request", "launch_values", "option_error",
    "parse_launch_configuration", "render_dashboard_manifest_json",
    "render_launch_options_table", "resolve_snapshot_launch_request",
    "startup_stage_files", "startup_stages",
    "FACTORY_REPOSITORY_TOOLING", "factory_tooling_defaults",
    "LaunchOptionManifest", "launch_option_manifest", "launch_options_router",
    "validate_options", "write_dashboard_manifest",
]
