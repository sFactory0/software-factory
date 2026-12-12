"""Build an OpenShell OCI image from the same Image Manifest as Modal sandboxes.

The manifest is authoritative for packages, pinned tools, skills and optional layers.
This module renders those declarations into a Dockerfile and a build context, so an
OpenShell sandbox gets the same declared toolset while its startup stays non-root.

Each manifest layer becomes one committed Dockerfile `RUN`: a download, its checksum,
extraction and removal share a layer, and files are chowned in the layer that creates
them. That keeps transient bytes and ownership copies out of the published image.
"""

from __future__ import annotations

import hashlib
import io
import re
import tarfile
from pathlib import Path
from typing import Iterable

from shared.image._manifest import manifest
from shared.image._paths import REPO_ROOT, SHARED_DIR
from shared.image._render import render_skills_commands, render_steps
from shared.image._versions import VERSION_CONTEXT

BASE_STAGE = manifest.base.image.registry
SANDBOX_UID = 1000
SANDBOX_HOME = "/sandbox"
DEFAULT_LAYERS = ("t3_opencode", "browser", "t3_runtime")
PUBLISHED_REPOSITORY = "software-factory-openshell"
POLICY_NAME = "openshell-policy.yaml"
# OpenShell refuses Docker-in-sandbox and skips the root SSH service (ADR 0189), so the
# packages that exist for Modal only are left out of this image rather than copied.
OPEN_SHELL_APT_EXCLUSIONS = frozenset(
    {"docker.io", "docker-buildx", "docker-compose-v2", "openssh-server"}
)
_SSH_STEP_MARKERS = ("/run/sshd", "/etc/ssh/sshd_config.d", "ssh-keygen -A")
_HOME_PATH = re.compile(r"(?<![\w/])/root(?=[/\s;|&]|$)")
_SKIPPED_NAMES = frozenset({"__pycache__", ".DS_Store"})
_SKIPPED_SUFFIXES = (".pyc",)


def _relative_context_path(path: Path) -> str:
    """A path inside the build context's `factory/` directory."""
    resolved = path.resolve()
    try:
        return str(resolved.relative_to((REPO_ROOT / "sandboxes").resolve()))
    except ValueError:
        return str(resolved.relative_to(REPO_ROOT.resolve()))


def _run(commands: Iterable[str]) -> str:
    """One committed Dockerfile RUN for a group of commands.

    Files created, chowned or removed inside this group are committed once, so a
    temporary download or an ownership fix never becomes a second copy in a later
    layer. Docker keeps the line continuations readable in the generated context.
    """
    steps = [command.strip().rstrip(";") for command in commands if command.strip()]
    if not steps:
        return ""
    return "RUN set -eux; " + "; \\\n    ".join(steps)


def _sandbox_path(path: str) -> str:
    """The sandbox user's home path for a manifest path rooted at root's home."""
    if path == "/root":
        return SANDBOX_HOME
    if path.startswith("/root/"):
        return SANDBOX_HOME + path[len("/root") :]
    return path


def _sandbox_home(command: str) -> str:
    """Rewrite root-home paths in a rendered manifest command for the sandbox user."""
    return _HOME_PATH.sub(SANDBOX_HOME, command)


def _is_ssh_step(command: str) -> bool:
    """Whether a base install step configures the root SSH service OpenShell skips."""
    return any(marker in command for marker in _SSH_STEP_MARKERS)


def _apt_install(packages: Iterable[str]) -> str:
    """One apt install that removes its package lists before the layer commits."""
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
        install = _sandbox_path(tool.install)
        commands.append(
            f"install -D -m {mode} /tmp/factory/{_relative_context_path(source)} {install}"
        )
        if tool.in_scripts_dir:
            name = Path(install).name
            commands.append(
                f"mkdir -p {SANDBOX_HOME}/.scripts; ln -sf {install} {SANDBOX_HOME}/.scripts/{name}"
            )
            for alias in tool.scripts_aliases:
                commands.append(f"ln -sf {install} {SANDBOX_HOME}/.scripts/{alias}")
        for alias in tool.bin_aliases:
            commands.append(f"ln -sf {install} /usr/local/bin/{alias}")
    return commands


def _layer_groups(enabled: Iterable[str]) -> tuple[list[str], list[tuple[str, list[str]]], list[str]]:
    """Return (env assignments, one command group per enabled layer, PATH prefixes).

    A group is committed as one Dockerfile RUN, so a download, its checksum, its
    extraction and its removal share a layer. Files under the sandbox home are
    chowned in the group that creates them, never from a later layer.
    """
    env: list[str] = []
    groups: list[tuple[str, list[str]]] = []
    prefixes: list[str] = []
    for layer in sorted(manifest.layers, key=lambda item: item.rank):
        if layer.id not in enabled:
            continue
        env.extend(f"{key}={value}" for key, value in layer.env.items())
        prefixes.extend(_sandbox_path(prefix) for prefix in layer.path_prefixes)
        commands: list[str] = []
        if layer.apt:
            commands.append(_apt_install(layer.apt))
        for command in render_steps(layer.install, VERSION_CONTEXT):
            if layer.id == "browser" and command.startswith("chmod -R 777 /root/.cache/ms-playwright"):
                # The browser cache is created under the sandbox home, so its mode is
                # already right. The chmod would commit a second copy of every browser file.
                continue
            if layer.id == "t3_runtime" and command == "/opt/t3/t3 browser setup":
                # OpenShell runs as an unprivileged container user without host AppArmor control. T3's browser setup
                # writes and loads an AppArmor profile; the startup script disables Chrome's sandbox instead.
                continue
            commands.append(_sandbox_home(command))
        for staged in layer.files:
            source = Path(staged.source)
            if not source.is_file():
                continue
            mode = "0755" if staged.install.startswith("/usr/local/bin") else "0644"
            commands.append(
                f"install -D -m {mode} /tmp/factory/{_relative_context_path(source)} {_sandbox_path(staged.install)}"
            )
        commands.extend(_layer_cleanup(layer.id))
        if commands:
            groups.append((layer.id, commands))
    return env, groups, prefixes


def _layer_cleanup(layer_id: str) -> list[str]:
    """Remove build caches and fix home ownership inside the layer that created them."""
    if layer_id == "t3_opencode":
        return [
            f"chown -R {SANDBOX_UID}:{SANDBOX_UID} {SANDBOX_HOME}/.opencode",
            f"for path in .bashrc .bash_profile .profile; do "
            f"[ ! -e {SANDBOX_HOME}/$path ] || chown {SANDBOX_UID}:{SANDBOX_UID} {SANDBOX_HOME}/$path; done",
        ]
    if layer_id == "browser":
        return [
            "rm -rf /var/lib/apt/lists/*",
            f"rm -rf {SANDBOX_HOME}/.cache/uv /tmp/uv-cache",
            f"chown -R {SANDBOX_UID}:{SANDBOX_UID} {SANDBOX_HOME}/.cache/ms-playwright",
        ]
    if layer_id == "modal_tooling":
        return [
            f"rm -rf {SANDBOX_HOME}/.cache/pip /tmp/pip-cache",
            f"chown -R {SANDBOX_UID}:{SANDBOX_UID} {SANDBOX_HOME}/.modal",
        ]
    if layer_id == "t3_runtime":
        return [
            f"rm -rf {SANDBOX_HOME}/.npm /tmp/npm-cache",
            f"chown -R {SANDBOX_UID}:{SANDBOX_UID} {SANDBOX_HOME}/.t3",
        ]
    if layer_id == "react_native":
        return [f"chown -R {SANDBOX_UID}:{SANDBOX_UID} {SANDBOX_HOME}/.gradle"]
    return []


def _home_commands() -> list[str]:
    """Install the tools, startup files and skills under the sandbox user's home."""
    startup = manifest.base.startup_stages
    skills = manifest.base.skills
    commands = [*_tool_commands()]
    commands.append(
        f"install -D -m 0755 /tmp/factory/shared/openshell-startup.sh {SANDBOX_HOME}/.startup/openshell-startup.sh"
    )
    commands.append(
        f"mkdir -p {_sandbox_path(startup.install)}; "
        f"cp -a /tmp/factory/{_relative_context_path(Path(startup.source))}/. {_sandbox_path(startup.install)}/"
    )
    commands.append(
        f"mkdir -p {_sandbox_path(skills.install)} {SANDBOX_HOME}/.agents; "
        f"cp -a /tmp/factory/{_relative_context_path(Path(skills.source))}/. {_sandbox_path(skills.install)}/"
    )
    commands.extend(_sandbox_home(command) for command in render_skills_commands(skills))
    commands.append(f"sed -i 's#/root#/sandbox#g' {SANDBOX_HOME}/.gitconfig 2>/dev/null || true")
    commands.append(
        f"chown -R {SANDBOX_UID}:{SANDBOX_UID} {SANDBOX_HOME}/.startup {SANDBOX_HOME}/.agents "
        f"{SANDBOX_HOME}/.scripts {SANDBOX_HOME}/.git-hooks {SANDBOX_HOME}/.gemini "
        f"{SANDBOX_HOME}/.bash_aliases {SANDBOX_HOME}/.gitconfig"
    )
    return commands


def dockerfile(*, layers: Iterable[str] = DEFAULT_LAYERS) -> str:
    """The complete Dockerfile text for one OpenShell image build."""
    enabled = tuple(dict.fromkeys((*DEFAULT_LAYERS, *layers)))
    env, layer_groups, prefixes = _layer_groups(enabled)
    base_env = [f"{key}={value}" for key, value in manifest.base.env.items()]
    # Package-manager caches live outside the home so their layers can delete them
    # before committing. Each install group removes the one it fills.
    build_env = [
        f"HOME={SANDBOX_HOME}",
        f"PLAYWRIGHT_BROWSERS_PATH={SANDBOX_HOME}/.cache/ms-playwright",
        "UV_CACHE_DIR=/tmp/uv-cache",
        "npm_config_cache=/tmp/npm-cache",
        "PIP_CACHE_DIR=/tmp/pip-cache",
    ]
    environment = "\n".join(f"ENV {line}" for line in (*base_env, *build_env, *env))
    apt = [package for package in manifest.base.apt if package not in OPEN_SHELL_APT_EXCLUSIONS]
    base_commands = [
        _sandbox_home(command)
        for command in render_steps(manifest.base.install, VERSION_CONTEXT)
        if not _is_ssh_step(command)
    ]
    setup_commands = [
        # The Docker driver inherits the image user's supplementary groups. T3's
        # node-pty needs the tty group to open the devpts slave devices.
        f"useradd --create-home --home-dir {SANDBOX_HOME} --shell /bin/bash "
        f"--uid {SANDBOX_UID} --gid {SANDBOX_UID} --non-unique sandbox || true",
        "usermod -aG tty ubuntu",
        f"mkdir -p {SANDBOX_HOME}",
        f"chown {SANDBOX_UID}:{SANDBOX_UID} {SANDBOX_HOME}",
        _apt_install(apt),
        *base_commands,
        # The NodeSource setup script runs apt-get update after the base install,
        # so reclaim the lists once more before this group commits.
        "rm -rf /var/lib/apt/lists/*",
        # Corepack creates .cache while this group runs. Own the XDG roots here so
        # later layers and the runtime can add entries beside the published caches.
        f"mkdir -p {SANDBOX_HOME}/.cache {SANDBOX_HOME}/.config {SANDBOX_HOME}/.local",
        f"chown -R {SANDBOX_UID}:{SANDBOX_UID} {SANDBOX_HOME}/.cache "
        f"{SANDBOX_HOME}/.config {SANDBOX_HOME}/.local",
    ]
    path = ":".join((*prefixes, "/usr/local/bin", "/usr/local/sbin", "/usr/bin", "/usr/sbin", "/bin", "/sbin"))
    parts = [
        "# Generated from sandboxes/shared/image/manifest.yaml by sandbox.openshell._image.",
        "# Do not edit by hand: edit the manifest and regenerate the build context.",
        f"FROM {BASE_STAGE}",
        environment,
        _run(setup_commands),
        "COPY factory /tmp/factory",
        _run(_home_commands()),
        *(_run(commands) for _, commands in layer_groups),
        f"ENV PATH={path}",
        f"USER {SANDBOX_UID}:{SANDBOX_UID}",
        "WORKDIR /sandbox",
        'CMD ["/sandbox/.startup/openshell-startup.sh"]',
        "",
    ]
    return "\n".join(parts)


def _context_sources() -> tuple[tuple[Path, str], ...]:
    """(repository directory, path under `factory/`) for every directory the image copies."""
    return (
        (SHARED_DIR, "shared"),
        (REPO_ROOT / "scripts", "scripts"),
        (REPO_ROOT / "sandboxes" / "scripts", "scripts"),
    )


def _skipped(relative: Path) -> bool:
    return any(part in _SKIPPED_NAMES for part in relative.parts) or relative.suffix in _SKIPPED_SUFFIXES


def _context_files(sources: Iterable[tuple[Path, str]] | None = None) -> dict[str, Path]:
    """Every file the image copies, keyed by its path under `factory/`.

    The build context and the image fingerprint both read this mapping, so they cannot
    disagree. A later source overrides an earlier one at the same path, as `sandboxes/scripts`
    overlays `scripts/`. Bytecode and OS metadata are skipped so a local run cannot change the image.
    The OpenShell policy is runtime configuration, delivered at launch, so it is not image content:
    editing it selects no new image.
    """
    files: dict[str, Path] = {}
    for source, target in (_context_sources() if sources is None else sources):
        if not source.is_dir():
            continue
        for path in sorted(source.rglob("*")):
            relative = path.relative_to(source)
            if path.is_file() and not _skipped(relative):
                files[f"{target}/{relative.as_posix()}"] = path
    files.pop(f"shared/{POLICY_NAME}", None)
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


def environment_fingerprint(*, layers: Iterable[str] = DEFAULT_LAYERS, sources: Iterable[tuple[Path, str]] | None = None) -> str:
    """The identity of one OpenShell environment image: a sha256 over its Dockerfile and every file it copies.

    A change to the Image Manifest, a startup script, a skill or a helper selects a new fingerprint,
    so a published tag or a cached local image is never reused for different content. Permission
    bits count because `COPY` keeps them.
    """
    digest = hashlib.sha256(dockerfile(layers=layers).encode("utf-8"))
    for arcname, path in sorted(_context_files(sources).items()):
        mode = "x" if path.stat().st_mode & 0o111 else "-"
        content = hashlib.sha256(path.read_bytes()).hexdigest()
        digest.update(f"{arcname}\0{mode}\0{content}\n".encode("utf-8"))
    return digest.hexdigest()


def published_repository(owner: str) -> str:
    """The public GHCR repository that holds the environment images for one owner."""
    return f"ghcr.io/{owner.strip().lower()}/{PUBLISHED_REPOSITORY}"


def published_tag(*, layers: Iterable[str] = DEFAULT_LAYERS) -> str:
    """The registry tag of one environment, named by its fingerprint; a tag is never reused for other content."""
    return f"env-{environment_fingerprint(layers=layers)}"


def local_image_tag(image_digest: str) -> str:
    """The local Docker tag a launch gives a pulled image, named by its registry digest so a cached copy is exact."""
    return f"software-factory-openshell:{image_digest.removeprefix('sha256:')}"


def policy_text() -> str:
    """The OpenShell filesystem and network policy applied when a sandbox is created. It is runtime configuration, not part of the image's software."""
    return (SHARED_DIR / POLICY_NAME).read_text(encoding="utf-8")
