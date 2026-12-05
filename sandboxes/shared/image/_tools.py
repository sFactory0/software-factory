"""The files the Shared Base Image stages, declared once.

`TOOLS` is the single table. `BASE_IMAGE_FILES` and `BASE_TOOL_COMMANDS` are
generated from it in table order. The generated command text must stay
byte-identical to the image Modal has cached, so the table keeps the order of
the original hand-written lists (see `Chmod` for the one exception).

To add a tool, add one row here."""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path, PurePosixPath

from ._paths import SHARED_DIR, _resolve_file, _SCRIPTS_SEARCH_DIRS

BIN_DIR = "/usr/local/bin"
SCRIPTS_DIR = "/root/.scripts"

LOCAL_STARTUP_SCRIPT = SHARED_DIR / "startup.sh"
# The factory's startup artifacts stay in a hidden directory, like the staged scripts and secrets of ADR 0043, so a
# sandbox's home directory lists its projects and not the machinery that boots them. startup.sh finds its stages next
# to itself, so the stage directory keeps its name inside .startup.
REMOTE_STARTUP_SCRIPT = "/root/.startup/startup.sh"
# A Filesystem Snapshot captured before the move holds the visible startup script; a snapshot launch falls back to it.
LEGACY_REMOTE_STARTUP_SCRIPT = "/root/startup.sh"
LOCAL_STARTUP_STAGES_DIR = SHARED_DIR / "startup.d"
REMOTE_STARTUP_STAGES_DIR = str(PurePosixPath(REMOTE_STARTUP_SCRIPT).with_name("startup.d"))
LOCAL_ALIASES_BASH = SHARED_DIR / "aliases.bash"
REMOTE_ALIASES_BASH = "/root/.bash_aliases"
LOCAL_GITCONFIG = SHARED_DIR / "gitconfig"
REMOTE_GITCONFIG = "/root/.gitconfig"
LOCAL_SETUP_SCRIPT = _resolve_file("setup.sh", *_SCRIPTS_SEARCH_DIRS)
REMOTE_SETUP_SCRIPT = "/root/.scripts/setup.sh"
LOCAL_GHLS = _resolve_file("ghls", *_SCRIPTS_SEARCH_DIRS)
REMOTE_GHLS = "/usr/local/bin/ghls"
LOCAL_GHPR = _resolve_file("ghpr", *_SCRIPTS_SEARCH_DIRS)
REMOTE_GHPR = "/usr/local/bin/ghpr"
LOCAL_GHCLONE = _resolve_file("ghclone", *_SCRIPTS_SEARCH_DIRS)
REMOTE_GHCLONE = "/usr/local/bin/ghclone"
LOCAL_PUSH_REPO_ENV = _resolve_file("push_repo_env.py", *_SCRIPTS_SEARCH_DIRS)
REMOTE_PUSH_REPO_ENV = "/usr/local/bin/push-repo-env"
LOCAL_PULL_REPO_ENV = _resolve_file("pull_repo_env.py", *_SCRIPTS_SEARCH_DIRS)
REMOTE_PULL_REPO_ENV = "/usr/local/bin/pull-repo-env"
LOCAL_CREATE_DB = _resolve_file("create_db.py", *_SCRIPTS_SEARCH_DIRS)
REMOTE_CREATE_DB = "/usr/local/bin/create-db"
LOCAL_CREATE_S3 = _resolve_file("create_s3.py", *_SCRIPTS_SEARCH_DIRS)
REMOTE_CREATE_S3 = "/usr/local/bin/create-s3"
LOCAL_CREATE_APP = _resolve_file("create_app.py", *_SCRIPTS_SEARCH_DIRS)
REMOTE_CREATE_APP = "/usr/local/bin/create-app"
LOCAL_T3_USAGE_SYNC = SHARED_DIR / "t3_usage_sync.py"
REMOTE_T3_USAGE_SYNC = "/usr/local/bin/t3-usage-sync"
LOCAL_T3_USAGE_LAYOUT = SHARED_DIR / "t3_usage_layout.py"
REMOTE_T3_USAGE_LAYOUT = "/usr/local/bin/t3_usage_layout.py"
LOCAL_T3_USAGE_SLIM = SHARED_DIR / "t3_usage_slim.py"
REMOTE_T3_USAGE_SLIM = "/usr/local/bin/t3_usage_slim.py"
LOCAL_T3_USAGE_ROOTS = SHARED_DIR / "t3_usage_roots.py"
REMOTE_T3_USAGE_ROOTS = "/usr/local/bin/t3_usage_roots.py"
LOCAL_WRITING_MODEL = SHARED_DIR / "writing_model.py"
REMOTE_WRITING_MODEL = "/usr/local/lib/factory/writing_model.py"
LOCAL_POST_CHECKOUT_HOOK = SHARED_DIR / "git-hooks" / "post-checkout"
REMOTE_POST_CHECKOUT_HOOK = "/root/.git-hooks/post-checkout"
LOCAL_DESKTOP_SERVICE = SHARED_DIR / "desktop-service"
REMOTE_DESKTOP_SERVICE = "/usr/local/bin/desktop-service"


class Chmod(Enum):
    """Where a tool's `chmod +x` lands. The image's command text fixes these positions."""

    GROUP = "group"  # the one `chmod +x` command, in table order
    GROUP_LAST = "group_last"  # the same command, after every other tool
    AFTER_LINKS = "after_links"  # its own command, after the symlinks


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


TOOLS: tuple[Tool, ...] = (
    Tool("startup", LOCAL_STARTUP_SCRIPT, REMOTE_STARTUP_SCRIPT),
    Tool("aliases-bash", LOCAL_ALIASES_BASH, REMOTE_ALIASES_BASH),
    Tool("gitconfig", LOCAL_GITCONFIG, REMOTE_GITCONFIG),
    Tool("setup", LOCAL_SETUP_SCRIPT, REMOTE_SETUP_SCRIPT, chmod=Chmod.GROUP_LAST),
    Tool("ghls", LOCAL_GHLS, REMOTE_GHLS, chmod=Chmod.GROUP, in_scripts_dir=True),
    Tool("ghpr", LOCAL_GHPR, REMOTE_GHPR, chmod=Chmod.GROUP, in_scripts_dir=True),
    Tool("ghclone", LOCAL_GHCLONE, REMOTE_GHCLONE, chmod=Chmod.GROUP, in_scripts_dir=True),
    Tool(
        "push-repo-env",
        LOCAL_PUSH_REPO_ENV,
        REMOTE_PUSH_REPO_ENV,
        chmod=Chmod.GROUP,
        in_scripts_dir=True,
        bin_aliases=("push_repo_env.py",),
    ),
    Tool(
        "pull-repo-env",
        LOCAL_PULL_REPO_ENV,
        REMOTE_PULL_REPO_ENV,
        chmod=Chmod.GROUP,
        in_scripts_dir=True,
        bin_aliases=("pull_repo_env.py",),
    ),
    Tool(
        "create-db",
        LOCAL_CREATE_DB,
        REMOTE_CREATE_DB,
        chmod=Chmod.GROUP,
        in_scripts_dir=True,
        bin_aliases=("create_db.py",),
    ),
    Tool(
        "create-s3",
        LOCAL_CREATE_S3,
        REMOTE_CREATE_S3,
        chmod=Chmod.GROUP,
        in_scripts_dir=True,
        bin_aliases=("create_s3.py",),
    ),
    Tool(
        "create-app",
        LOCAL_CREATE_APP,
        REMOTE_CREATE_APP,
        chmod=Chmod.GROUP,
        in_scripts_dir=True,
        bin_aliases=("create_app.py",),
    ),
    Tool(
        "t3-usage-sync",
        LOCAL_T3_USAGE_SYNC,
        REMOTE_T3_USAGE_SYNC,
        chmod=Chmod.GROUP,
        in_scripts_dir=True,
        bin_aliases=("t3_usage_sync",),
        refresh_on_restore=True,
    ),
    Tool("t3-usage-layout", LOCAL_T3_USAGE_LAYOUT, REMOTE_T3_USAGE_LAYOUT, refresh_on_restore=True),
    Tool("t3-usage-slim", LOCAL_T3_USAGE_SLIM, REMOTE_T3_USAGE_SLIM, refresh_on_restore=True),
    Tool("t3-usage-roots", LOCAL_T3_USAGE_ROOTS, REMOTE_T3_USAGE_ROOTS, refresh_on_restore=True),
    Tool("writing-model", LOCAL_WRITING_MODEL, REMOTE_WRITING_MODEL),
    Tool("post-checkout", LOCAL_POST_CHECKOUT_HOOK, REMOTE_POST_CHECKOUT_HOOK, chmod=Chmod.AFTER_LINKS),
    Tool("desktop-service", LOCAL_DESKTOP_SERVICE, REMOTE_DESKTOP_SERVICE, chmod=Chmod.GROUP),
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
            raise ValueError(f"{tool.name}: in_scripts_dir needs an install path under {BIN_DIR}")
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
    commands = [f"chmod +x {' '.join(t.install for t in (*group, *group_last))} 2>/dev/null || true"]
    commands += [_symlink(t.install, f"{BIN_DIR}/{alias}") for t in tools for alias in t.bin_aliases]
    commands.append(f"mkdir -p {SCRIPTS_DIR}")
    for tool in tools:
        if tool.in_scripts_dir:
            commands.append(_symlink(tool.install, f"{SCRIPTS_DIR}/{PurePosixPath(tool.install).name}"))
        commands += [_symlink(tool.install, f"{SCRIPTS_DIR}/{alias}") for alias in tool.scripts_aliases]
    commands += [f"chmod +x {t.install} 2>/dev/null || true" for t in tools if t.chmod is Chmod.AFTER_LINKS]
    return tuple(commands)


validate_tools(TOOLS)

BASE_IMAGE_FILES: list[tuple[Path, str]] = [(tool.source, tool.install) for tool in TOOLS]
BASE_TOOL_COMMANDS: tuple[str, ...] = _tool_commands(TOOLS)


def restore_refresh_files(tools: tuple[Tool, ...] = TOOLS) -> dict[str, list[str | int]]:
    """What a launch from a Filesystem Snapshot reinstalls: `{install path: [text, file mode]}`.

    The usage sync decides what the T3 Code Persistent Storage Volume receives, so a snapshot
    captured before ADR 0156 must not keep running its old copy (ADR 0156, amendment for #382).
    A tool the image makes executable stays executable."""
    return {
        tool.install: [tool.source.read_text(encoding="utf-8"), 0o755 if tool.chmod else 0o644]
        for tool in tools
        if tool.refresh_on_restore
    }
