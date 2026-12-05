"""Launch Options: everything a Development Sandbox can be launched with, declared once (ADR 0150).

``LAUNCH_OPTIONS`` is a table of ``LaunchOption`` entries. The command line, the launcher, the Builder's
Sandbox Features and the CLI reference are derived from it; ``LaunchRequest`` and the feature models stay
explicit classes pinned to it by agreement tests. Each option also names the startup stage scripts it owns
(``shared/startup.d``, run by ``startup.sh``) and the optional image layers it adds (``shared.image``).
"""

from __future__ import annotations

from ._cli import add_launch_arguments, launch_values
from ._defaults import FACTORY_REPOSITORY_TOOLING, factory_tooling_defaults
from ._docs import render_launch_options_table
from ._effects import LaunchEffects, apply_launch_options
from ._manifest import LaunchOptionManifest, launch_option_manifest
from ._option import EnvVar, LaunchOption, Tunnel, UnconditionalEffect
from ._rules import active_options, image_layers, option_error
from ._routes import router as launch_options_router
from ._stages import STARTUP_PHASES, Phase, Stage
from ._startup import check_stage_files, startup_stage_files, startup_stages
from ._table import LAUNCH_OPTIONS, MEMORY_ERROR, UNCONDITIONAL_EFFECTS
from ._validate import validate_options

__all__ = [
    "LAUNCH_OPTIONS", "UNCONDITIONAL_EFFECTS", "MEMORY_ERROR", "STARTUP_PHASES", "EnvVar", "LaunchEffects", "LaunchOption", "Phase", "Stage",
    "Tunnel", "UnconditionalEffect", "active_options", "add_launch_arguments", "apply_launch_options", "check_stage_files", "image_layers",
    "launch_values", "option_error", "render_launch_options_table", "startup_stage_files", "startup_stages",
    "FACTORY_REPOSITORY_TOOLING", "factory_tooling_defaults",
    "LaunchOptionManifest", "launch_option_manifest", "launch_options_router",
    "validate_options",
]
