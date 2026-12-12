"""Build an OpenShell OCI image from the same Image Manifest as Modal sandboxes.

The manifest is authoritative for packages, pinned tools, skills and optional layers.
This module renders those declarations into a Dockerfile and a build context, so an
OpenShell sandbox gets the same declared toolset while its startup stays non-root.
"""

from __future__ import annotations

import io
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Iterable

from shared.image._manifest import manifest
from shared.image._paths import REPO_ROOT, SHARED_DIR
from shared.image._render import render_skills_commands, render_steps
from shared.image._versions import VERSION_CONTEXT

BASE_STAGE = manifest.base.image.registry
SANDBOX_UID = 1000
DEFAULT_LAYERS = ("t3_opencode", "browser", "t3_runtime")


def _relative_context_path(path: Path) -> str:
    """A path inside the build context's `factory/` directory."""
    resolved = path.resolve()
    try:
        return str(resolved.relative_to((REPO_ROOT / "sandboxes").resolve()))
    except ValueError:
        return str(resolved.relative_to(REPO_ROOT.resolve()))


def _run(command: str) -> str:
    return f"RUN set -eux; {command}"


def _tool_lines() -> list[str]:
    lines: list[str] = []
    for tool in manifest.base.tools:
        source = Path(tool.source)
        if not source.is_file():
            continue
        mode = "0755" if tool.chmod is not None else "0644"
        install = tool.install
        lines.append(_run(f"install -D -m {mode} /tmp/factory/{_relative_context_path(source)} {install}"))
        if tool.in_scripts_dir:
            name = Path(install).name
            lines.append(_run(f"mkdir -p /root/.scripts; ln -sf {install} /root/.scripts/{name}"))
            for alias in tool.scripts_aliases:
                lines.append(_run(f"ln -sf {install} /root/.scripts/{alias}"))
        for alias in tool.bin_aliases:
            lines.append(_run(f"ln -sf {install} /usr/local/bin/{alias}"))
    return lines


def _layer_blocks(enabled: Iterable[str]) -> tuple[list[str], list[str], list[str]]:
    """Return (env assignments, Dockerfile RUN lines, PATH prefixes) for the enabled manifest layers."""
    env: list[str] = []
    lines: list[str] = []
    prefixes: list[str] = []
    for layer in sorted(manifest.layers, key=lambda item: item.rank):
        if layer.id not in enabled:
            continue
        env.extend(f"{key}={value}" for key, value in layer.env.items())
        prefixes.extend(prefix.replace("/root", "/sandbox", 1) for prefix in layer.path_prefixes)
        if layer.apt:
            packages = " ".join(layer.apt)
            lines.append(_run(f"apt-get update; apt-get install -y --no-install-recommends {packages}; rm -rf /var/lib/apt/lists/*"))
        commands = render_steps(layer.install, VERSION_CONTEXT)
        lines.extend(_run(command) for command in commands)
        for staged in layer.files:
            source = Path(staged.source)
            if not source.is_file():
                continue
            mode = "0755" if staged.install.startswith("/usr/local/bin") else "0644"
            lines.append(
                _run(f"install -D -m {mode} /tmp/factory/{_relative_context_path(source)} {staged.install}")
            )
    return env, lines, prefixes


def dockerfile(*, layers: Iterable[str] = DEFAULT_LAYERS) -> str:
    """The complete Dockerfile text for one OpenShell image build."""
    enabled = tuple(dict.fromkeys((*DEFAULT_LAYERS, *layers)))
    env, layer_lines, prefixes = _layer_blocks(enabled)
    base_env = [f"{key}={value}" for key, value in manifest.base.env.items()]
    environment = "\n".join(f"ENV {line}" for line in (*base_env, *env))
    base_commands = [*render_steps(manifest.base.install, VERSION_CONTEXT)]
    apt = " ".join(manifest.base.apt)
    tool_lines = _tool_lines()
    skill_commands = [*render_skills_commands(manifest.base.skills)]
    startup = manifest.base.startup_stages
    skills = manifest.base.skills
    home_copy = (
        f"useradd --no-create-home --home-dir /sandbox --shell /bin/bash --uid {SANDBOX_UID} --non-unique sandbox || true; "
        "mkdir -p /sandbox; cp -a /root/. /sandbox/; "
        "sed -i 's#/root/#/sandbox/#g' /sandbox/.gitconfig 2>/dev/null || true; "
        "mkdir -p /sandbox/.gemini/config; ln -sfn /sandbox/.agents/skills /sandbox/.gemini/config/skills; "
        f"chown -R {SANDBOX_UID}:{SANDBOX_UID} /sandbox"
    )
    path = ":".join((*prefixes, "/usr/local/bin", "/usr/local/sbin", "/usr/bin", "/usr/sbin", "/bin", "/sbin"))
    parts = [
        "# Generated from sandboxes/shared/image/manifest.yaml by sandbox.openshell._image.",
        "# Do not edit by hand: edit the manifest and regenerate the build context.",
        f"FROM {BASE_STAGE}",
        environment,
        _run(f"apt-get update; apt-get install -y --no-install-recommends {apt}; rm -rf /var/lib/apt/lists/*"),
        *(f"{_run(command)}" for command in base_commands),
        "COPY factory /tmp/factory",
        *tool_lines,
        _run(
            "install -D -m 0755 /tmp/factory/shared/openshell-startup.sh /root/.startup/openshell-startup.sh"
        ),
        _run(
            f"mkdir -p {startup.install}; cp -a /tmp/factory/{_relative_context_path(Path(startup.source))}/. {startup.install}/"
        ),
        _run(f"mkdir -p {skills.install} /root/.agents; cp -a /tmp/factory/{_relative_context_path(Path(skills.source))}/. {skills.install}/"),
        *(_run(command) for command in skill_commands),
        *layer_lines,
        _run(home_copy),
        "ENV HOME=/sandbox",
        f"ENV PATH={path}",
        f"USER {SANDBOX_UID}:{SANDBOX_UID}",
        "WORKDIR /sandbox",
        'CMD ["/sandbox/.startup/openshell-startup.sh"]',
        "",
    ]
    return "\n".join(parts)


def build_context(*, layers: Iterable[str] = DEFAULT_LAYERS) -> bytes:
    """A gzipped tar with the Dockerfile and the repository files it copies."""
    with tempfile.TemporaryDirectory(prefix="factory-openshell-image-") as directory:
        root = Path(directory)
        factory = root / "factory"
        shutil.copytree(SHARED_DIR, factory / "shared")
        scripts = REPO_ROOT / "scripts"
        if scripts.is_dir():
            shutil.copytree(scripts, factory / "scripts")
        sandbox_scripts = REPO_ROOT / "sandboxes" / "scripts"
        if sandbox_scripts.is_dir():
            shutil.copytree(sandbox_scripts, factory / "scripts", dirs_exist_ok=True)
        (root / "Dockerfile").write_text(dockerfile(layers=layers), encoding="utf-8")
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w:gz") as archive:
            for item in ("Dockerfile", "factory"):
                archive.add(root / item, arcname=item)
        return output.getvalue()


def image_tag(manifest_digest: str, layers: Iterable[str]) -> str:
    suffix = "-".join(sorted(dict.fromkeys(layers))) or "base"
    return f"software-factory-openshell:{manifest_digest}-{suffix}".lower()
