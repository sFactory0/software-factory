"""The one published Development Sandbox environment image (ADR 0201, ADR 0221).

Modal, OpenShell, and Docker Cloud start from the same OCI image, built from the
Image Manifest by the Environment Image workflow and published to public Docker
Hub. The image is root-based, because Modal always runs containers as root, and
it also carries a complete `/sandbox` home for the unprivileged OpenShell user.
Modal ignores the image `USER`; OpenShell's policy selects uid 1000.

The Dockerfile is generated, not hand-written: a `run` group is one committed
Dockerfile `RUN` so a download, its checksum, its extraction and its removal
share a layer. Files under `/sandbox` are copied from `/root` in the final
group, after every optional layer has written its home files.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import subprocess
import tarfile
from collections.abc import Iterable, Mapping
from pathlib import Path

from ._manifest import manifest
from ._paths import REPO_ROOT, SHARED_DIR
from ._render import render_skills_commands, render_steps
from ._tools import BASE_TOOL_COMMANDS
from ._versions import VERSION_CONTEXT

BASE_STAGE = manifest.base.image.registry
SANDBOX_UID = 1000
SANDBOX_HOME = "/sandbox"
ROOT_HOME = "/root"
DEFAULT_LAYERS = ("t3_opencode", "browser", "t3_runtime")
ENVIRONMENT_LAYERS = frozenset(DEFAULT_LAYERS)
DOCKER_HUB = "docker.io"
DEFAULT_DOCKERHUB_OWNER = "youngmahesh"
PUBLISHED_REPOSITORY = "software-factory-environment"
PLAYWRIGHT_HOME = "/opt/ms-playwright"
OPENCODE_HOME = "/opt/opencode"
POLICY_NAME = "openshell-policy.yaml"
_SKIPPED_NAMES = frozenset({"__pycache__", ".DS_Store", ".git", "node_modules", ".next", "_skills_source"})
_SKIPPED_SUFFIXES = (".pyc",)
_CONTEXT_APP_TEMPLATE = "app-template"
_CONTEXT_SANDBOX = "sandboxes/sandbox"
# The local paths that belong to the OpenShell policy at launch time, not to the image.
_RUNTIME_ONLY = frozenset({f"shared/{POLICY_NAME}"})


def _relative_context_path(path: Path) -> str:
    """A path inside the build context's `factory/` directory."""
    resolved = path.resolve()
    for base in (REPO_ROOT, REPO_ROOT.parent):
        try:
            return str(resolved.relative_to(base.resolve()))
        except ValueError:
            continue
    raise ValueError(f"path is outside the build context: {resolved}")


def _run(commands: Iterable[str]) -> str:
    """One committed Dockerfile RUN for a group of commands."""
    steps = [command.strip().rstrip(";") for command in commands if command.strip()]
    if not steps:
        return ""
    return "RUN set -eux; " + "; \\\n    ".join(steps)


def _home_path(command: str) -> str:
    """Rewrite root-home paths in a rendered manifest command."""
    pattern = re.compile(r"(?<![\w/])/root(?=[/\s;|&]|$)")
    return pattern.sub(ROOT_HOME, command)


def _apt_install(packages: Iterable[str]) -> str:
    return (
        f"apt-get update; apt-get install -y --no-install-recommends {' '.join(packages)}; "
        "rm -rf /var/lib/apt/lists/*"
    )


def _tool_commands() -> list[str]:
    commands: list[str] = []
    for tool in manifest.base.tools:
        source = Path(tool.source)
        if not source.is_file():
            continue
        mode = "0755" if tool.chmod is not None else "0644"
        install = _home_path(tool.install)
        commands.append(
            f"install -D -m {mode} /tmp/factory/{_relative_context_path(source)} {install}"
        )
    return commands


def _layer_groups(enabled: Iterable[str]) -> tuple[list[str], list[tuple[str, list[str]]], list[str]]:
    """Return (env assignments, one command group per enabled layer, PATH prefixes)."""
    env: list[str] = []
    groups: list[tuple[str, list[str]]] = []
    prefixes: list[str] = []
    for layer in sorted(manifest.layers, key=lambda item: item.rank):
        if layer.id not in enabled:
            continue
        env.extend(f"{key}={value}" for key, value in layer.env.items())
        prefixes.extend(_path_prefix(prefix) for prefix in layer.path_prefixes)
        commands: list[str] = []
        if layer.apt:
            commands.append(_apt_install(layer.apt))
        for command in render_steps(layer.install, VERSION_CONTEXT):
            if layer.id == "browser" and command.startswith("chmod -R 777 /root/.cache/ms-playwright"):
                # The browser cache lives under /opt and is shared by both homes. It is
                # world-readable already; a recursive chmod would commit a second copy.
                continue
            if layer.id == "t3_runtime" and command == "/opt/t3/t3 browser setup":
                # Modal's adapter layer runs this as root. The OpenShell policy cannot
                # load an AppArmor profile, so its startup disables Chrome's sandbox.
                continue
            commands.append(_home_path(command))
        for staged in layer.files:
            source = Path(staged.source)
            if not source.is_file():
                continue
            mode = "0755" if staged.install.startswith("/usr/local/bin") else "0644"
            commands.append(
                f"install -D -m {mode} /tmp/factory/{_relative_context_path(source)} {_home_path(staged.install)}"
            )
        commands.extend(_layer_cleanup(layer.id))
        if commands:
            groups.append((layer.id, commands))
    return env, groups, prefixes


def _path_prefix(prefix: str) -> str:
    """The shared location of a layer binary directory that was installed in a home."""
    if prefix.startswith(f"{ROOT_HOME}/.opencode"):
        return OPENCODE_HOME + prefix[len(f"{ROOT_HOME}/.opencode") :]
    return prefix


def _layer_cleanup(layer_id: str) -> list[str]:
    """Remove build caches and move shared caches outside either home."""
    if layer_id == "t3_opencode":
        return [
            f"mv {ROOT_HOME}/.opencode {OPENCODE_HOME}",
            f"ln -sfn {OPENCODE_HOME} {ROOT_HOME}/.opencode",
        ]
    if layer_id == "browser":
        return [
            "rm -rf /var/lib/apt/lists/*",
            f"rm -rf {ROOT_HOME}/.cache/uv /tmp/uv-cache",
            f"chmod -R a+rX {PLAYWRIGHT_HOME}",
        ]
    if layer_id == "modal_tooling":
        return [
            f"rm -rf {ROOT_HOME}/.cache/pip /tmp/pip-cache",
            "chmod -R a+rX /opt/modal-env",
        ]
    if layer_id == "t3_runtime":
        return [
            f"rm -rf {ROOT_HOME}/.npm /tmp/npm-cache",
            f"mkdir -p {ROOT_HOME}/.t3/userdata",
        ]
    if layer_id == "react_native":
        return ["chmod -R a+rX /opt/android-sdk"]
    return []


def _home_commands(layers: Iterable[str]) -> list[str]:
    """Install the tools, startup files and skills under root's home, and stage the factory runtime."""
    startup = manifest.base.startup_stages
    skills = manifest.base.skills
    commands = ["mkdir -p /sandbox", *_tool_commands()]
    commands.append(
        f"mkdir -p {_home_path(startup.install)}; "
        f"cp -a /tmp/factory/{_relative_context_path(Path(startup.source))}/. {_home_path(startup.install)}/"
    )
    commands.append(
        f"mkdir -p {_home_path(skills.install)} {ROOT_HOME}/.agents; "
        f"cp -a /tmp/factory/{_relative_context_path(Path(skills.source))}/. {_home_path(skills.install)}/"
    )
    commands.extend(_home_path(command) for command in render_skills_commands(skills))
    commands.extend(_home_path(command) for command in BASE_TOOL_COMMANDS)
    commands.extend(
        [
            f"mkdir -p /opt/app-template; cp -a /tmp/factory/{_CONTEXT_APP_TEMPLATE}/. /opt/app-template/",
            (
                f"mkdir -p /opt/sandboxes/sandbox /opt/sandboxes/shared; "
                f"cp -a /tmp/factory/{_CONTEXT_SANDBOX}/. /opt/sandboxes/sandbox/; "
                f"cp -a /tmp/factory/shared/. /opt/sandboxes/shared/"
            ),
            "python3 -c \"import pathlib, site; pathlib.Path(site.getsitepackages()[0], 'software_factory.pth').write_text('/opt/sandboxes\\n')\"",
        ]
    )
    if "t3_runtime" in layers:
        commands.append(
            f"mkdir -p {SANDBOX_HOME}/.startup; "
            f"install -D -m 0755 /tmp/factory/shared/openshell-startup.sh {SANDBOX_HOME}/.startup/openshell-startup.sh"
        )
    return commands


def _sandbox_home_commands() -> list[str]:
    """Create the OpenShell home from the root home after every optional layer has run."""
    copies = (".agents", ".scripts", ".git-hooks", ".config", ".local", ".t3")
    shell_files = (".bash_aliases", ".gitconfig")
    quoted = " ".join(f"{ROOT_HOME}/{name}" for name in copies)
    shell = " ".join(f"{ROOT_HOME}/{name}" for name in shell_files)
    return [
        (
            f"useradd --create-home --home-dir {SANDBOX_HOME} --shell /bin/bash "
            f"--uid {SANDBOX_UID} --gid {SANDBOX_UID} --non-unique sandbox || true"
        ),
        "usermod -aG tty sandbox || true",
        "usermod -aG tty ubuntu || true",
        f"mkdir -p {SANDBOX_HOME}",
        f"for path in {quoted}; do if [ -e \"$path\" ]; then cp -a \"$path\" {SANDBOX_HOME}/; fi; done",
        f"for path in {shell}; do if [ -e \"$path\" ]; then cp -a \"$path\" {SANDBOX_HOME}/; fi; done",
        f"ln -sfn {OPENCODE_HOME} {SANDBOX_HOME}/.opencode",
        f"sed -i 's#/root#/sandbox#g' {SANDBOX_HOME}/.gitconfig 2>/dev/null || true",
        f"mkdir -p {SANDBOX_HOME}/.t3/userdata",
        f"chown -R {SANDBOX_UID}:{SANDBOX_UID} {SANDBOX_HOME}",
        "rm -rf /tmp/factory",
    ]


def dockerfile(*, layers: Iterable[str] = DEFAULT_LAYERS) -> str:
    """The complete Dockerfile text for one shared environment image build."""
    enabled = tuple(dict.fromkeys((*DEFAULT_LAYERS, *layers)))
    env, layer_groups, prefixes = _layer_groups(enabled)
    base_env = [f"{key}={value}" for key, value in manifest.base.env.items()]
    build_env = [
        "HOME=/root",
        f"PLAYWRIGHT_BROWSERS_PATH={PLAYWRIGHT_HOME}",
        "UV_CACHE_DIR=/tmp/uv-cache",
        "npm_config_cache=/tmp/npm-cache",
        "PIP_CACHE_DIR=/tmp/pip-cache",
    ]
    environment = "\n".join(
        f"ENV {line}" for line in (*base_env, *build_env, *env)
    )
    setup_commands = [
        _apt_install(manifest.base.apt),
        *(_home_path(command) for command in render_steps(manifest.base.install, VERSION_CONTEXT)),
        "rm -rf /var/lib/apt/lists/*",
        f"mkdir -p {ROOT_HOME}/.cache {ROOT_HOME}/.config {ROOT_HOME}/.local",
    ]
    path = ":".join(
        (
            *prefixes,
            "/usr/local/bin",
            "/usr/local/sbin",
            "/usr/bin",
            "/usr/sbin",
            "/bin",
            "/sbin",
        )
    )
    parts = [
        "# Generated from sandboxes/shared/image/manifest.yaml by shared.image._dockerfile.",
        "# Do not edit by hand: edit the manifest and regenerate the build context.",
        f"FROM {BASE_STAGE}",
        environment,
        _run(setup_commands),
        "COPY factory /tmp/factory",
        _run(_home_commands(enabled)),
        *(_run(commands) for _, commands in layer_groups),
        _run(_sandbox_home_commands()),
        f"ENV PATH={path}",
        f"USER {SANDBOX_UID}:{SANDBOX_UID}",
        f"WORKDIR {SANDBOX_HOME}",
        'CMD ["sleep", "infinity"]',
        "",
    ]
    return "\n".join(parts)


def _context_sources() -> tuple[tuple[Path, str], ...]:
    """(repository directory, path under `factory/`) for every directory the image copies."""
    return (
        (SHARED_DIR, "shared"),
        (REPO_ROOT / "scripts", "scripts"),
        (REPO_ROOT.parent / _CONTEXT_APP_TEMPLATE, _CONTEXT_APP_TEMPLATE),
        (REPO_ROOT / "sandbox", _CONTEXT_SANDBOX),
    )


def _skipped(relative: Path) -> bool:
    return any(part in _SKIPPED_NAMES for part in relative.parts) or relative.suffix in _SKIPPED_SUFFIXES


def _tracked_names(source: Path) -> frozenset[str] | None:
    """The paths git tracks under `source`, relative to it, or None when `source` is not in a git checkout.

    Untracked and git-ignored files are local output (build directories, editor files), not part of the commit that
    CI builds from, so they never change a fingerprint. A clean checkout tracks exactly the files it holds, so its
    fingerprint is the same as a copy of those files outside git.
    """
    try:
        listed = subprocess.run(
            ["git", "-C", str(source), "ls-files", "-z"], capture_output=True, check=False, timeout=60
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if listed.returncode != 0:
        return None
    return frozenset(os.fsdecode(name) for name in listed.stdout.split(b"\0") if name)


def _context_files(sources: Iterable[tuple[Path, str]] | None = None) -> dict[str, Path]:
    """Every file the image copies, keyed by its path under `factory/`.

    Inside a git checkout only the tracked files count; elsewhere every file does.
    """
    files: dict[str, Path] = {}
    for source, target in (_context_sources() if sources is None else sources):
        if not source.is_dir():
            continue
        tracked = _tracked_names(source)
        for path in sorted(source.rglob("*")):
            relative = path.relative_to(source)
            if not path.is_file() or _skipped(relative):
                continue
            if tracked is not None and relative.as_posix() not in tracked:
                continue
            files[f"{target}/{relative.as_posix()}"] = path
    for name in _RUNTIME_ONLY:
        files.pop(name, None)
    return files


def build_context(*, layers: Iterable[str] = DEFAULT_LAYERS) -> bytes:
    """A gzipped tar with the Dockerfile and every file under `factory/`, for the image workflow to build."""
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz", dereference=True) as archive:
        text = dockerfile(layers=layers).encode("utf-8")
        info = tarfile.TarInfo("Dockerfile")
        info.size = len(text)
        archive.addfile(info, io.BytesIO(text))
        for arcname, path in sorted(_context_files().items()):
            archive.add(path, arcname=f"factory/{arcname}", recursive=False)
    return output.getvalue()


def environment_fingerprint(
    *, layers: Iterable[str] = DEFAULT_LAYERS, sources: Iterable[tuple[Path, str]] | None = None
) -> str:
    """The identity of one environment image: a sha256 over its Dockerfile and every tracked file it copies."""
    digest = hashlib.sha256(dockerfile(layers=layers).encode("utf-8"))
    for arcname, path in sorted(_context_files(sources).items()):
        mode = "x" if path.stat().st_mode & 0o111 else "-"
        content = hashlib.sha256(path.read_bytes()).hexdigest()
        digest.update(f"{arcname}\0{mode}\0{content}\n".encode("utf-8"))
    return digest.hexdigest()


MODAL_ENVIRONMENT_LAYERS = (*DEFAULT_LAYERS, "modal_tooling")


def checkout_context_sources(root: Path) -> tuple[tuple[Path, str], ...]:
    """The directories the image copies from a checkout whose repository root is `root` (the same set as `_context_sources`)."""
    return (
        (root / "sandboxes" / "shared", "shared"),
        (root / "sandboxes" / "scripts", "scripts"),
        (root / _CONTEXT_APP_TEMPLATE, _CONTEXT_APP_TEMPLATE),
        (root / "sandboxes" / "sandbox", _CONTEXT_SANDBOX),
    )


def environment_tags_for_checkout(root: Path) -> tuple[str, ...]:
    """The default and Modal environment tags a checkout at `root` publishes, for the pinned-commit check (ADR 0215)."""
    sources = checkout_context_sources(root)
    return tuple(
        f"env-{environment_fingerprint(layers=layers, sources=sources)}"
        for layers in (DEFAULT_LAYERS, MODAL_ENVIRONMENT_LAYERS)
    )


def resolve_owner(env: Mapping[str, str] | None = None) -> str:
    """The Docker Hub namespace that holds the environment images for this Factory."""
    source = env if env is not None else os.environ
    owner = (source.get("DOCKERHUB_OWNER") or "").strip() or DEFAULT_DOCKERHUB_OWNER
    return owner.lower()


def published_repository(owner: str) -> str:
    """The public Docker Hub repository that holds the environment images for one namespace."""
    return f"{DOCKER_HUB}/{owner.strip().lower()}/{PUBLISHED_REPOSITORY}"


def published_tag(*, layers: Iterable[str] = DEFAULT_LAYERS) -> str:
    """The registry tag of one environment, named by its fingerprint."""
    return f"env-{environment_fingerprint(layers=layers)}"


def local_image_tag(image_digest: str) -> str:
    """The local Docker tag a launch gives a pulled image, named by its registry digest."""
    return f"software-factory-environment:{image_digest.removeprefix('sha256:')}"
