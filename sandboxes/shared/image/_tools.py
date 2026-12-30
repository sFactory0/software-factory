"""The files the Shared Base Image stages, declared in `manifest.yaml`.

`TOOLS` is the single table. `BASE_IMAGE_FILES` and `BASE_TOOL_COMMANDS` are
generated from it in table order. The generated command text must stay
byte-identical to the image Modal has cached, so the table keeps the order of
the original hand-written lists (see `Chmod` for the one exception).

To add a tool, add one row to `manifest.yaml`; the public names below follow it.
"""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path, PurePosixPath

from ._manifest import manifest

BIN_DIR = "/usr/local/bin"
SCRIPTS_DIR = "/root/.scripts"

# Snapshot compatibility: a Filesystem Snapshot captured before ADR 0157 holds
# the visible startup script; a snapshot launch falls back to it.
LEGACY_REMOTE_STARTUP_SCRIPT = "/root/startup.sh"
LOCAL_STARTUP_STAGES_DIR = manifest.base.startup_stages.source
REMOTE_STARTUP_STAGES_DIR = manifest.base.startup_stages.install


class Chmod(Enum):
    """Where a tool's `chmod +x` lands. The image's command text fixes these positions."""

    GROUP = "group"  # the one `chmod +x` command, in table order
    GROUP_LAST = "group_last"  # the same command, after every other tool
    AFTER_LINKS = "after_links"  # its own command, after the symlinks


_CHMOD = {
    "group": Chmod.GROUP,
    "group_last": Chmod.GROUP_LAST,
    "after_links": Chmod.AFTER_LINKS,
}


@dataclass(frozen=True)
class Tool:
    """One file staged into the Shared Base Image.

    `install` is the path inside the image. `in_scripts_dir` links it into
    `/root/.scripts` under its own basename. `bin_aliases` and `scripts_aliases`
    are extra symlink names in `/usr/local/bin` and `/root/.scripts`.
    `refresh_on_restore` marks a file that a launch from a Filesystem Snapshot
    reinstalls, because a snapshot otherwise keeps the build it was captured from
    (see `restore_refresh_files`)."""

    name: str
    source: Path
    install: str
    chmod: Chmod | None = None
    in_scripts_dir: bool = False
    bin_aliases: tuple[str, ...] = ()
    scripts_aliases: tuple[str, ...] = ()
    refresh_on_restore: bool = False


TOOLS: tuple[Tool, ...] = tuple(
    Tool(
        name=spec.name,
        source=spec.source,
        install=spec.install,
        chmod=_CHMOD.get(spec.chmod),
        in_scripts_dir=spec.in_scripts_dir,
        bin_aliases=spec.bin_aliases,
        scripts_aliases=spec.scripts_aliases,
        refresh_on_restore=spec.refresh_on_restore,
    )
    for spec in manifest.base.tools
)

_BY_NAME = {tool.name: tool for tool in TOOLS}


def _paths(name: str) -> tuple[Path, str]:
    tool = _BY_NAME[name]
    return tool.source, tool.install


(LOCAL_STARTUP_SCRIPT, REMOTE_STARTUP_SCRIPT) = _paths("startup")
(LOCAL_ALIASES_BASH, REMOTE_ALIASES_BASH) = _paths("aliases-bash")
(LOCAL_GITCONFIG, REMOTE_GITCONFIG) = _paths("gitconfig")
(LOCAL_SETUP_SCRIPT, REMOTE_SETUP_SCRIPT) = _paths("setup")
(LOCAL_GHLS, REMOTE_GHLS) = _paths("ghls")
(LOCAL_GHPR, REMOTE_GHPR) = _paths("ghpr")
(LOCAL_GHCLONE, REMOTE_GHCLONE) = _paths("ghclone")
(LOCAL_PUSH_REPO_ENV, REMOTE_PUSH_REPO_ENV) = _paths("push-repo-env")
(LOCAL_PULL_REPO_ENV, REMOTE_PULL_REPO_ENV) = _paths("pull-repo-env")
(LOCAL_DEV_LOGIN, REMOTE_DEV_LOGIN) = _paths("local-dev-login")
(LOCAL_CREATE_DB, REMOTE_CREATE_DB) = _paths("create-db")
(LOCAL_CREATE_S3, REMOTE_CREATE_S3) = _paths("create-s3")
(LOCAL_CREATE_APP, REMOTE_CREATE_APP) = _paths("create-app")
(LOCAL_T3_USAGE_SYNC, REMOTE_T3_USAGE_SYNC) = _paths("t3-usage-sync")
(LOCAL_T3_USAGE_LAYOUT, REMOTE_T3_USAGE_LAYOUT) = _paths("t3-usage-layout")
(LOCAL_T3_USAGE_LAYOUT_STRICT, REMOTE_T3_USAGE_LAYOUT_STRICT) = _paths(
    "t3-usage-layout-strict"
)
(LOCAL_T3_USAGE_COPY, REMOTE_T3_USAGE_COPY) = _paths("t3-usage-copy")
(LOCAL_T3_USAGE_SLIM, REMOTE_T3_USAGE_SLIM) = _paths("t3-usage-slim")
(LOCAL_T3_USAGE_ROOTS, REMOTE_T3_USAGE_ROOTS) = _paths("t3-usage-roots")
(LOCAL_WRITING_MODEL, REMOTE_WRITING_MODEL) = _paths("writing-model")
(LOCAL_POST_CHECKOUT_HOOK, REMOTE_POST_CHECKOUT_HOOK) = _paths("post-checkout")
(LOCAL_DESKTOP_SERVICE, REMOTE_DESKTOP_SERVICE) = _paths("desktop-service")
(LOCAL_REPO_BOOTSTRAP, REMOTE_REPO_BOOTSTRAP) = _paths("repo-bootstrap")
(LOCAL_WORKTREE_VENV, REMOTE_WORKTREE_VENV) = _paths("worktree-venv")
(LOCAL_CHECK_SOFTWARE_FACTORY, REMOTE_CHECK_SOFTWARE_FACTORY) = _paths(
    "check-software-factory"
)
(LOCAL_SANDBOX_CONTEXT_FORMAT, REMOTE_SANDBOX_CONTEXT_FORMAT) = _paths(
    "sandbox-context-format"
)


def validate_tools(tools: tuple[Tool, ...] = TOOLS) -> None:
    """Fails fast on a row that would produce a duplicate or an ambiguous link."""
    _require_unique([tool.name for tool in tools], "tool name")
    _require_unique([tool.install for tool in tools], "install path")

    bin_names = [alias for tool in tools for alias in tool.bin_aliases]
    bin_names += [PurePosixPath(t.install).name for t in tools if _in_bin(t.install)]
    _require_unique(bin_names, f"{BIN_DIR} link name")

    for tool in tools:
        if tool.in_scripts_dir and not _in_bin(tool.install):
            raise ValueError(
                f"{tool.name}: in_scripts_dir needs an install path under {BIN_DIR}"
            )
    scripts_names = [PurePosixPath(t.install).name for t in tools if t.in_scripts_dir]
    scripts_names += [alias for tool in tools for alias in tool.scripts_aliases]
    _require_unique(scripts_names, f"{SCRIPTS_DIR} link name")


def _in_bin(install: str) -> bool:
    return install.startswith(f"{BIN_DIR}/")


def _require_unique(values: list[str], what: str) -> None:
    seen: set[str] = set()
    for value in values:
        if value in seen:
            raise ValueError(f"duplicate {what}: {value}")
        seen.add(value)


def _symlink(target: str, link: str) -> str:
    return f"ln -sf {target} {link} 2>/dev/null || true"


def _tool_commands(tools: tuple[Tool, ...]) -> tuple[str, ...]:
    """Generates the base image's chmod and symlink commands, in their historical order."""
    group = [t for t in tools if t.chmod is Chmod.GROUP]
    group_last = [t for t in tools if t.chmod is Chmod.GROUP_LAST]
    commands = [
        f"chmod +x {' '.join(t.install for t in (*group, *group_last))} 2>/dev/null || true"
    ]
    commands += [
        _symlink(t.install, f"{BIN_DIR}/{alias}")
        for t in tools
        for alias in t.bin_aliases
    ]
    commands.append(f"mkdir -p {SCRIPTS_DIR}")
    for tool in tools:
        if tool.in_scripts_dir:
            commands.append(
                _symlink(
                    tool.install, f"{SCRIPTS_DIR}/{PurePosixPath(tool.install).name}"
                )
            )
        commands += [
            _symlink(tool.install, f"{SCRIPTS_DIR}/{alias}")
            for alias in tool.scripts_aliases
        ]
    commands += [
        f"chmod +x {t.install} 2>/dev/null || true"
        for t in tools
        if t.chmod is Chmod.AFTER_LINKS
    ]
    return tuple(commands)


validate_tools(TOOLS)

BASE_IMAGE_FILES: list[tuple[Path, str]] = [
    (tool.source, tool.install) for tool in TOOLS
]
BASE_TOOL_COMMANDS: tuple[str, ...] = _tool_commands(TOOLS)


def _refreshed(tool: Tool) -> list[str | int]:
    return [tool.source.read_text(encoding="utf-8"), 0o755 if tool.chmod else 0o644]


def restore_refresh_files(
    tools: tuple[Tool, ...] = TOOLS,
) -> dict[str, list[str | int]]:
    """What a launch from a Filesystem Snapshot reinstalls: `{install path: [text, file mode]}`.

    The usage sync decides what the T3 Code Persistent Storage Volume receives, so a snapshot
    captured before ADR 0156 must not keep running its old copy (ADR 0156, amendment for #382).
    A tool the image makes executable stays executable."""
    return {tool.install: _refreshed(tool) for tool in tools if tool.refresh_on_restore}


def restore_provider_plan_files(
    tools: tuple[Tool, ...] = TOOLS,
) -> dict[str, list[str | int]]:
    """The Provider Plan interpreter files a snapshot refresh carries in its own argv payload.

    Keeping them separate from the usage-sync and agent-default payload lets each compressed payload stay
    within Modal's total argv budget (ADR 0206, #1130); a snapshot captured before the plan interpreter
    still gets current code."""
    return {
        tool.install: _refreshed(tool)
        for tool in tools
        if tool.refresh_on_restore and tool.name in {"provider-setup", "provider-setup-files"}
    }
