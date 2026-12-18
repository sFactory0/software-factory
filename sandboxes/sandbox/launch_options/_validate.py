"""Self-validation of the Launch Option table (ADR 0148 decision 3): a bad entry fails when the module loads."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from shared.image import OPTIONAL_LAYER_IDS

from ._defaults import FACTORY_REPOSITORY_TOOLING
from ._hooks import HOOKS
from ._option import LaunchOption, UnconditionalEffect
from ._stages import STAGE_NAME, STARTUP_PHASES


def _unique(label: str, values: Sequence) -> None:
    seen: set = set()
    for value in values:
        if value in seen:
            raise ValueError(f"launch options: duplicate {label} {value!r}")
        seen.add(value)


def validate_options(
    options: Sequence[LaunchOption], unconditional: Sequence[UnconditionalEffect] | None = None,
) -> None:
    """Raises ValueError when names, flags or ranks repeat, or a referenced option, hook, phase or layer does not exist."""
    if unconditional is None:
        from ._table import UNCONDITIONAL_EFFECTS
        unconditional = UNCONDITIONAL_EFFECTS
    names = {option.name for option in options}
    _unique("name", [option.name for option in options])
    _unique("flag", [flag for option in options for flag in option.flags])
    _unique("match_rank", [option.match_rank for option in options if option.matched])
    _unique("tunnel rank", [option.tunnel.rank for option in options if option.tunnel])
    _validate_stages((*options, *unconditional))
    _validate_image_layers((*options, *unconditional))
    for option in options:
        if option.kind not in ("switch", "value"):
            raise ValueError(f"launch option {option.name!r}: kind must be 'switch' or 'value'")
        if not all(flag.startswith("--") for flag in option.flags):
            raise ValueError(f"launch option {option.name!r}: flags must start with '--'")
        if option.flag != "--" + option.name.replace("_", "-"):
            raise ValueError(f"launch option {option.name!r}: flag {option.flag!r} does not match its name")
        if not option.help or not option.doc:
            raise ValueError(f"launch option {option.name!r}: help text and doc are required")
        references = [
            *option.requires, *option.conflicts, *option.implies,
            *(var.option for var in option.env if var.option), *([option.tunnel.option] if option.tunnel else []),
        ]
        for reference in references:
            if reference not in names:
                raise ValueError(f"launch option {option.name!r} refers to unknown option {reference!r}")
        if option.choices:
            if option.kind != "value":
                raise ValueError(f"launch option {option.name!r}: choices need a value option")
            _unique(f"choice of {option.name!r}", [value for value, _ in option.choices])
            if any(not value or not label for value, label in option.choices):
                raise ValueError(f"launch option {option.name!r}: every choice needs a value and a label")
            if option.default is not None and option.default not in {value for value, _ in option.choices}:
                raise ValueError(f"launch option {option.name!r}: default {option.default!r} is not one of its choices")
        for var in option.env:
            if sum((var.value is not None, var.option is not None, var.instance_name)) != 1:
                raise ValueError(f"launch option {option.name!r}: env {var.name} needs exactly one source")
        if option.hook is not None and option.hook not in HOOKS:
            raise ValueError(f"launch option {option.name!r} names unknown hook {option.hook!r}")
        if option.requires_error and not option.requires:
            raise ValueError(f"launch option {option.name!r}: requires_error without requires")
    _validate_dashboard(options, names)
    for effect in unconditional:
        for var in effect.env:
            if sum((var.value is not None, var.option is not None, var.instance_name)) != 1:
                raise ValueError(f"unconditional effect {effect.name!r}: env {var.name} needs exactly one source")
        if effect.hook is not None and effect.hook not in HOOKS:
            raise ValueError(f"unconditional effect {effect.name!r} names unknown hook {effect.hook!r}")


def _validate_stages(options: Sequence[LaunchOption | UnconditionalEffect]) -> None:
    phases = [phase.name for phase in STARTUP_PHASES]
    _unique("startup phase", phases)
    stages = [(option, stage) for option in options for stage in option.stage]
    for option, stage in stages:
        if stage.phase not in phases:
            raise ValueError(f"launch option {option.name!r}: stage {stage.name!r} is in unknown phase {stage.phase!r}")
        if not STAGE_NAME.fullmatch(stage.name) or not 0 <= stage.rank <= 99:
            raise ValueError(f"launch option {option.name!r}: bad stage name or rank {stage.name!r} {stage.rank!r}")
    _unique("stage rank in its phase", [(stage.phase, stage.rank) for _, stage in stages])
    _unique("stage name in its phase", [(stage.phase, stage.name) for _, stage in stages])
    for phase in phases:  # startup.sh refuses an empty phase, so a phase without a stage could never run
        if not any(stage.phase == phase for _, stage in stages):
            raise ValueError(f"startup phase {phase!r} has no stage")


def _validate_image_layers(options: Sequence[LaunchOption | UnconditionalEffect]) -> None:
    claimed = [layer for option in options for layer in option.image_layers]
    for layer in claimed:
        if layer not in OPTIONAL_LAYER_IDS:
            raise ValueError(f"launch options: unknown image layer {layer!r}")
    _unique("image layer owner", claimed)
    for layer in OPTIONAL_LAYER_IDS:
        if layer not in claimed:
            raise ValueError(f"launch options: image layer {layer!r} belongs to no option")


def validate_stage_files(options: Sequence[LaunchOption | UnconditionalEffect], stages_dir: Path) -> None:
    """Raises ValueError unless ``stages_dir`` holds exactly the stage scripts the options declare."""
    declared = {stage.path for option in options for stage in option.stage}
    for path in sorted(declared):
        if not (stages_dir / path).is_file():
            raise ValueError(f"startup stage script {path} is missing from {stages_dir}")
    found = {file.relative_to(stages_dir).as_posix() for file in stages_dir.rglob("*") if file.is_file()}
    if found - declared:
        raise ValueError(f"startup.d holds scripts no launch option declares: {sorted(found - declared)}")


_BACKENDS = frozenset({"modal", "openshell", "docker"})


def _validate_dashboard(options: Sequence[LaunchOption], names: set[str]) -> None:
    orders: list[int] = []
    for option in options:
        dash = option.dashboard
        if dash is None:
            raise ValueError(f"launch option {option.name!r}: dashboard control metadata is required")
        if set(dash.backends) - _BACKENDS:
            raise ValueError(f"launch option {option.name!r}: dashboard backends {sorted(set(dash.backends) - _BACKENDS)} are unknown")
        if not dash.label:
            raise ValueError(f"launch option {option.name!r}: dashboard label is required")
        if dash.fresh not in ("editable", "hidden"):
            raise ValueError(f"launch option {option.name!r}: invalid dashboard fresh visibility {dash.fresh!r}")
        if dash.snapshot not in ("editable", "readonly", "omitted"):
            raise ValueError(f"launch option {option.name!r}: invalid dashboard snapshot visibility {dash.snapshot!r}")
        if dash.fresh_scope not in ("all", "repo", "standalone"):
            raise ValueError(f"launch option {option.name!r}: invalid dashboard fresh_scope {dash.fresh_scope!r}")
        if dash.applies_when is not None and dash.applies_when not in names:
            raise ValueError(f"launch option {option.name!r} dashboard applies_when refers to unknown option {dash.applies_when!r}")
        if dash.retained != (dash.snapshot == "readonly"):
            raise ValueError(f"launch option {option.name!r}: retained={dash.retained} must match snapshot='readonly'")
        if option.name in FACTORY_REPOSITORY_TOOLING and (
            dash.fresh != "hidden" or not dash.omit_when_hidden_in_fresh or dash.snapshot != "readonly"
        ):
            raise ValueError(
                f"launch option {option.name!r}: repository tooling must stay hidden/omitted in fresh and readonly in snapshot"
            )
        orders.append(dash.order)
    _unique("dashboard order", orders)
