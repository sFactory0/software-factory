"""The registry of generated blocks."""

from __future__ import annotations

from typing import Annotated, get_args, get_origin

from pydantic import BaseModel
from sandbox.agent_config._models import REGISTRY
from sandbox.credentials_map import render_credentials_map
from sandbox.host_config._docs import render_host_config_keys
from sandbox.launch_options import render_launch_options_table

from ._blocks import Generator

# Register a block by adding an entry, for example:
#   Generator("docs/reference/environment.md", "env-keys", render_env_keys),
# where render_env_keys() returns the Markdown body (no markers) for that block.


def _nested_models(annotation, path: str, in_collection: bool = False):
    """Yield `(model, prefix)` for nested BaseModels without inserting `.*` for single objects."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation, (f"{path}.*" if in_collection else path)
        return
    origin = get_origin(annotation)
    if origin is Annotated:
        args = get_args(annotation)
        if args:
            yield from _nested_models(args[0], path, in_collection=in_collection)
        return
    if origin in (list, dict, tuple, set):
        for arg in get_args(annotation):
            yield from _nested_models(arg, path, in_collection=True)
        return
    for arg in get_args(annotation):
        yield from _nested_models(arg, path, in_collection=in_collection)


def render_orchestration_sections() -> str:
    """Render the Orchestration Spec section and field catalog from its schema registry."""
    lines = ["| Section | Field | Description |", "| --- | --- | --- |"]

    def fields(model, prefix=""):
        for name, field in model.model_fields.items():
            path = f"{prefix}.{name}" if prefix else name
            label = name.replace("_", " ")
            description = field.description or f"Configured {label} value."
            yield path, description
            for nested, child_prefix in _nested_models(field.annotation, path):
                yield from fields(nested, child_prefix)

    for section in REGISTRY:
        for path, description in fields(section.model):
            lines.append(
                f"| **{section.title}** (`{section.name}`) | `{path}` | {description} |"
            )
    return "\n".join(lines)


GENERATORS: tuple[Generator, ...] = (
    Generator("AGENTS.md", "factory-host-credentials", render_credentials_map),
    Generator(
        "docs/reference/environment.md", "host-config-keys", render_host_config_keys
    ),
    Generator("docs/guides/cli.md", "launch-options", render_launch_options_table),
    Generator(
        "docs/guides/ai-tooling.md",
        "orchestration-sections",
        render_orchestration_sections,
    ),
)
