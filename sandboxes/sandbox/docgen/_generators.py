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


def render_image_tools() -> str:
    """Render the pinned tooling of the Shared Base Image from its manifest."""
    from shared.image._manifest import manifest

    versions = manifest.versions
    rows = (
        ("Node.js", versions.node_version, "Node.js release"),
        ("pnpm", versions.pnpm, "npm tarball"),
        ("ruff", versions.ruff, "uv tool"),
        ("uv", versions.uv_version, "GitHub release"),
        ("SOPS", versions.sops, "GitHub release"),
        ("cloudflared", versions.cloudflared_version, "GitHub release"),
        ("yq", versions.yq, "GitHub release"),
        ("GitHub CLI", versions.gh_version, "GitHub release"),
        ("T3 Code", versions.t3_version, "GitHub release"),
        ("Codex CLI", versions.codex_version, "npm"),
        ("Claude Code", versions.claude_code_version, "npm"),
        ("OpenCode", versions.opencode_version, "npm"),
        ("Antigravity", versions.antigravity_version, "Google release"),
        ("Google Chrome", versions.chrome_version, "xfce layer (.deb)"),
        ("Android CMake", versions.android_cmake_version, "react_native layer"),
        ("Android NDK", versions.android_ndk_version, "react_native layer"),
    )
    lines = ["| Tool | Version | Provided by |", "| :--- | :--- | :--- |"]
    lines += [f"| {name} | `{version}` | {source} |" for name, version, source in rows]
    packages = ", ".join(f"`{package}`" for package in manifest.base.apt)
    lines += ["", f"The base image also installs these apt packages: {packages}."]
    layers = ", ".join(f"`{layer.id}`" for layer in manifest.layers)
    lines += ["", f"Optional layers declared in the same manifest: {layers}."]
    return "\n".join(lines)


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
    Generator("docs/reference/credentials.md", "factory-host-credentials", render_credentials_map),
    Generator(
        "docs/reference/environment.md", "host-config-keys", render_host_config_keys
    ),
    Generator("docs/guides/cli.md", "launch-options", render_launch_options_table),
    Generator("docs/architecture/runtimes.md", "image-tools", render_image_tools),
    Generator(
        "docs/guides/ai-tooling.md",
        "orchestration-sections",
        render_orchestration_sections,
    ),
)
