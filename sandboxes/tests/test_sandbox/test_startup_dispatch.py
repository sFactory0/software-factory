"""The dispatch header of `shared/startup.sh`: stage scripts are found, sourced in order, and never skipped silently.

The header is run on its own, next to toy stage scripts in a temporary directory, so no test here executes a real
stage script or touches the host. The real script under a fake root is exercised by the tests that run the inlined
script (`test_cli_args`, `test_snapshots_startup`, `test_tooling_precedence`)."""

import shutil
import subprocess
from pathlib import Path

import pytest

from startup_support import HEADER_BEGIN, HEADER_END

from shared.image import LOCAL_STARTUP_SCRIPT, REMOTE_STARTUP_SCRIPT, REMOTE_STARTUP_STAGES_DIR

BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash is not installed, so the dispatch cannot be run")


def _header() -> str:
    lines = LOCAL_STARTUP_SCRIPT.read_text(encoding="utf-8").splitlines(keepends=True)
    return "".join(lines[lines.index(HEADER_BEGIN):lines.index(HEADER_END) + 1])


def _run(tmp_path: Path, body: str, *stages: tuple[str, str]):
    """Runs the header plus `body` as `<tmp>/startup.sh`; `stages` are (path in startup.d, script text)."""
    for relative, text in stages:
        path = tmp_path / "startup.d" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    script = tmp_path / "startup.sh"
    script.write_text("#!/usr/bin/env bash\nset -euo pipefail\nBRANCH=main\n" + _header() + body)
    return subprocess.run([BASH, str(script)], capture_output=True, text=True, cwd=tmp_path, env={"PATH": "/usr/bin:/bin"})


def test_stage_directory_sits_beside_the_script_in_a_hidden_image_directory():
    assert REMOTE_STARTUP_SCRIPT == "/root/.startup/startup.sh"
    assert str(Path(REMOTE_STARTUP_STAGES_DIR).parent) == str(Path(REMOTE_STARTUP_SCRIPT).parent)
    assert Path(REMOTE_STARTUP_SCRIPT).parent.name == ".startup"
    assert Path(REMOTE_STARTUP_STAGES_DIR).name == "startup.d"


def test_a_missing_stage_directory_fails_loudly_before_anything_runs(tmp_path):
    result = _run(tmp_path, 'echo started\nrun_startup_phase tooling\n')
    assert result.returncode == 1
    assert "startup stage directory" in result.stderr and "startup.d is missing" in result.stderr
    assert "refusing to start" in result.stderr
    assert result.stdout == ""


def test_a_phase_without_stage_scripts_fails_loudly(tmp_path):
    result = _run(tmp_path, "run_startup_phase tooling\necho after\n", ("daemons/10-a.sh", "true\n"))
    assert result.returncode == 1
    assert "no stage scripts for startup phase 'tooling'" in result.stderr
    assert "after" not in result.stdout


def test_stage_scripts_are_sourced_in_file_order_and_share_the_shell(tmp_path):
    result = _run(
        tmp_path, 'run_startup_phase tooling\necho "order=$ORDER marker=${MARKER:-unset}"\n',
        ("tooling/20-second.sh", 'ORDER="$ORDER-second"\n'),
        ("tooling/10-first.sh", 'ORDER=first\nMARKER=set-by-stage\n'),
        ("tooling/README.md", "not a script\n"),
        ("services/10-other-phase.sh", "exit 7\n"),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "order=first-second marker=set-by-stage\n"


def test_a_failing_stage_stops_the_script(tmp_path):
    result = _run(tmp_path, "run_startup_phase tooling\necho after\n", ("tooling/10-a.sh", "false\n"), ("tooling/20-b.sh", "echo b\n"))
    assert result.returncode == 1
    assert result.stdout == ""


def test_exit_in_a_stage_exits_the_script_with_its_status(tmp_path):
    result = _run(tmp_path, "run_startup_phase daemons\necho after\n", ("daemons/10-a.sh", "exit 9\n"))
    assert result.returncode == 9 and "after" not in result.stdout


def test_a_stage_that_ends_with_a_false_guard_does_not_stop_the_script(tmp_path):
    guarded = 'if [ "${ENABLE_NOTHING:-}" = "1" ]; then\n    echo ran\nfi\n'
    result = _run(tmp_path, "run_startup_phase tooling\necho after\n", ("tooling/10-guarded.sh", guarded))
    assert result.returncode == 0 and result.stdout == "after\n"
