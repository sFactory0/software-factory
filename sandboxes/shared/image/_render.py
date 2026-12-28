"""Renders the manifest's typed install steps into the exact shell commands.

The output is pinned by `test_image_run_commands_golden.py`. A step that
cannot produce its old text is a bug, not a reason to update the golden
literals.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from shared.t3_patches import T3_PATCH_SCRIPT

from ._manifest import (
    DownloadStep,
    InstallStep,
    NodeStep,
    NpmGlobalStep,
    PythonConstantStep,
    RunStep,
    SkillsSpec,
    SymlinkStep,
    TemplateStep,
    UvToolStep,
)

_TEMPLATE_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_PYTHON_CONSTANTS = {"T3_PATCH_SCRIPT": T3_PATCH_SCRIPT}


def render_steps(
    steps: Sequence[InstallStep], context: Mapping[str, str | int]
) -> tuple[str, ...]:
    """Renders every step in order."""
    commands: list[str] = []
    for step in steps:
        commands.extend(render_step(step, context))
    return tuple(commands)


def render_step(step: InstallStep, context: Mapping[str, str | int]) -> tuple[str, ...]:
    """Renders one step into the commands it adds."""
    if isinstance(step, RunStep):
        return (step.command,)
    if isinstance(step, TemplateStep):
        return (_substitute(step.command, context),)
    if isinstance(step, NodeStep):
        return (
            f"curl -fsSL https://deb.nodesource.com/setup_{_value(context, step.major)}.x | bash -",
            "apt-get install -y nodejs",
        )
    if isinstance(step, DownloadStep):
        return _render_download(step, context)
    if isinstance(step, NpmGlobalStep):
        return (_render_npm_global(step, context),)
    if isinstance(step, UvToolStep):
        command = (
            f"uv tool install --no-cache --no-python-downloads "
            f"--python {step.python} {step.wheel}"
        )
        return (command,)
    if isinstance(step, SymlinkStep):
        return (f"ln -sf {step.target} {step.link}",)
    if isinstance(step, PythonConstantStep):
        try:
            return (_PYTHON_CONSTANTS[step.name],)
        except KeyError as exc:
            raise ValueError(f"unknown python constant: {step.name}") from exc
    raise TypeError(f"unknown install step: {step!r}")


def render_skills_commands(skills: SkillsSpec) -> tuple[str, ...]:
    """The one `run_commands` block that prepares and links the skills directory."""
    return (
        skills.prepare,
        *(f"ln -s {link.target} {link.link}" for link in skills.links),
    )


def _render_download(
    step: DownloadStep, context: Mapping[str, str | int]
) -> tuple[str, ...]:
    if step.repo:
        version = _value(context, step.version or "")
        url = (
            f"https://github.com/{step.repo}/releases/download/{version}/"
            f"{(step.asset or '').format(version=version)}"
        )
    else:
        url = _substitute(step.url or "", context)
    # Each check runs before the file is used; a mismatch fails the RUN, so no layer keeps the file.
    commands = [f"curl -fsSL {url} -o {step.destination}"]
    if step.sha256:
        commands.append(f"echo '{_value(context, step.sha256)}  {step.destination}' | sha256sum -c -")
    elif step.sha512:
        commands.append(f"echo '{_value(context, step.sha512)}  {step.destination}' | sha512sum -c -")
    else:
        commands.append(f"echo '{_value(context, step.sha1 or '')}  {step.destination}' | sha1sum -c -")
    if step.size_bytes is not None:
        commands.append(f'test "$(stat -c %s {step.destination})" -eq {step.size_bytes}')
    if step.chmod:
        commands.append(f"chmod +x {step.destination}")
    return tuple(commands)


def _render_npm_global(step: NpmGlobalStep, context: Mapping[str, str | int]) -> str:
    parts = ["npm", "install", "-g"]
    if step.ignore_scripts:
        parts.append("--ignore-scripts")
    for package in step.packages:
        if package.version:
            parts.append(f"{package.name}@{_value(context, package.version)}")
        else:
            parts.append(package.name)
    return " ".join(parts)


def _substitute(command: str, context: Mapping[str, str | int]) -> str:
    def replace(match: re.Match[str]) -> str:
        return str(_value(context, match.group(1)))

    rendered = _TEMPLATE_RE.sub(replace, command)
    if "{{" in rendered:
        raise ValueError(f"unresolved template value in: {command}")
    return rendered


def _value(context: Mapping[str, str | int], name: str) -> str | int:
    try:
        return context[name]
    except KeyError as exc:
        raise ValueError(f"unknown manifest value: {name}") from exc
