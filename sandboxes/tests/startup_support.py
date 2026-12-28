"""The startup script as one text: `startup.sh` with its stage scripts inlined where the phases run them.

`shared/startup.sh` keeps the parts that are not option-specific and runs the phases of `shared/startup.d/`. Many
tests assert on the text of the whole script, and a few run it under an isolated fake root. They read it through
`inlined_startup()`, which returns the script a monolithic `startup.sh` would be: the stage scripts, in the order
the registry runs them, replace the dispatch lines, and the dispatch header is dropped."""

from __future__ import annotations

import atexit
from dataclasses import dataclass
import hashlib
import os
import re
import shlex
import shutil
import tempfile
from pathlib import Path

from sandbox.launch_options import startup_stages
from shared.image import LOCAL_STARTUP_SCRIPT, LOCAL_STARTUP_STAGES_DIR

HEADER_BEGIN = "# --- startup stages (begin) ---\n"
HEADER_END = "# --- startup stages (end) ---\n"
DISPATCH_LINE = re.compile(r"run_startup_phase (?P<phase>[a-z]+)\n")

_cache: dict[str, Path] = {}


def phase_files(phase: str, stages_dir: Path = LOCAL_STARTUP_STAGES_DIR) -> list[Path]:
    """The stage scripts of one phase in the order the registry runs them."""
    return [stages_dir / stage.path for stage, _ in startup_stages() if stage.phase == phase]


def inline_stages(main_text: str, stages_dir: Path = LOCAL_STARTUP_STAGES_DIR) -> str:
    """Drops the dispatch header and replaces each `run_startup_phase NAME` line with that phase's stage scripts."""
    lines = main_text.splitlines(keepends=True)
    begin = lines.index(HEADER_BEGIN)
    end = lines.index(HEADER_END)
    assert lines[end + 1] == "\n", "the dispatch header is followed by one blank line"
    out: list[str] = []
    for line in [*lines[:begin], *lines[end + 2:]]:
        match = DISPATCH_LINE.fullmatch(line)
        if match is None:
            out.append(line)
            continue
        out.extend(path.read_text(encoding="utf-8") for path in phase_files(match["phase"], stages_dir))
    return "".join(out)


def inlined_startup_text() -> str:
    return inlined_startup().read_text(encoding="utf-8")


def inlined_startup() -> Path:
    """A file named `startup.sh` holding the whole script, written once per test run outside the repository."""
    if "path" not in _cache:
        directory = Path(tempfile.mkdtemp(prefix="inlined-startup-"))
        atexit.register(shutil.rmtree, directory, ignore_errors=True)
        path = directory / "startup.sh"
        path.write_text(inline_stages(LOCAL_STARTUP_SCRIPT.read_text(encoding="utf-8")), encoding="utf-8")
        _cache["path"] = path
    return _cache["path"]


HOST_ETC_PATHS = (
    "/etc/environment",
    "/etc/timezone",
    "/etc/localtime",
    "/etc/software-factory-version.json",
    "/etc/workspace-target-dir",
)
RAW_HOST_ETC = re.compile(r"(?<![A-Za-z0-9_.-])/etc/")


@dataclass(frozen=True)
class StartupFakeRoot:
    """Temporary directories and stubs substituted for every host path `startup.sh` writes."""

    tmp: Path
    root: Path
    bin_dir: Path
    etc: Path
    run_sshd: Path
    ssh_keygen_log: Path
    script: Path

    @property
    def workspace_target_dir(self) -> Path:
        return self.etc / "workspace-target-dir"


def prepare_startup_fake_root(tmp: Path) -> StartupFakeRoot:
    """Creates the fake root, bin, etc, and ssh-keygen log used by a startup simulation."""
    root = tmp / "root"
    bin_dir = tmp / "bin"
    etc = tmp / "host-etc"
    for directory in (root, bin_dir, etc):
        directory.mkdir(parents=True)
    ssh_keygen_log = tmp / "ssh-keygen.log"
    (bin_dir / "repo-bootstrap").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (bin_dir / "ssh-keygen").write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$*" >> {shlex.quote(str(ssh_keygen_log))}\nexit 0\n',
        encoding="utf-8",
    )
    for stub in bin_dir.iterdir():
        stub.chmod(0o755)
    return StartupFakeRoot(tmp, root, bin_dir, etc, tmp / "run-sshd", ssh_keygen_log, tmp / "run_startup.sh")


def render_startup(
    fake: StartupFakeRoot,
    *,
    startup_sh: Path | None = None,
    after: str = "exit 0",
) -> Path:
    """Writes a copy of the startup script with all host writes redirected into `fake`, and guards leftover host paths."""
    text = (startup_sh or inlined_startup()).read_text(encoding="utf-8")
    replacements = (
        ("/root", str(fake.root)),
        ("/usr/local/bin", str(fake.bin_dir)),
        ("/etc/", f"{fake.etc}/"),
        ("/run/sshd", str(fake.run_sshd)),
        ("/usr/sbin/sshd", "true"),
        ("/var/log/dockerd.log", str(fake.tmp / "dockerd.log")),
        ("exec sleep infinity", after),
    )
    for host, isolated in replacements:
        text = text.replace(host, isolated)
    assert not RAW_HOST_ETC.search(text), "rendered startup script still writes a host /etc path"
    assert "/run/sshd" not in text, "rendered startup script still writes host /run/sshd"
    fake.script.write_text(text, encoding="utf-8")
    return fake.script


def host_etc_state() -> dict[str, tuple | None]:
    """Fingerprints the host /etc files startup writes so tests can assert they stayed unchanged."""
    state: dict[str, tuple | None] = {}
    for name in HOST_ETC_PATHS:
        path = Path(name)
        if path.is_symlink():
            state[name] = ("link", os.readlink(path))
        elif path.exists():
            info = path.stat()
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                digest = None
            state[name] = ("file", info.st_size, info.st_mtime_ns, digest)
        else:
            state[name] = None
    return state


def assert_startup_isolated(
    fake: StartupFakeRoot,
    host_before: dict[str, tuple | None],
    *,
    workspace: Path | str,
) -> None:
    """Asserts a startup simulation stayed in its fake root and resolved the expected workspace path."""
    assert host_etc_state() == host_before, "startup simulation modified a real host /etc file"
    assert fake.run_sshd.is_dir(), "startup must create its redirected /run/sshd directory"
    assert fake.ssh_keygen_log.is_file(), "startup must invoke the stubbed ssh-keygen"
    assert "-A" in fake.ssh_keygen_log.read_text(encoding="utf-8").split(), "ssh-keygen must be called with -A"
    target_file = fake.workspace_target_dir
    assert target_file.is_file(), "startup must write its redirected /etc/workspace-target-dir"
    assert target_file.read_text(encoding="utf-8").strip() == str(workspace)
    assert (fake.etc / "environment").is_file()
    assert (fake.etc / "software-factory-version.json").is_file()
