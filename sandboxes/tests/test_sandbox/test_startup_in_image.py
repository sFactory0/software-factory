"""`startup.sh` and its `startup.d` stage scripts are baked into the image together (ADR 0150 decision 5, ADR 0157).

The launcher runs `bash /root/.startup/startup.sh`; the script finds `startup.d` beside itself and refuses to start
without it, so a fresh launch needs both in the Shared Base Image. A Filesystem Snapshot restores the filesystem it was
taken from: it holds its own startup artifacts, either under `/root/.startup` or at `/root/startup.sh` from before the
move, and runs them unchanged."""

import importlib
import tomllib
from pathlib import Path, PurePosixPath
from unittest.mock import patch

from shared.image import (
    LOCAL_STARTUP_SCRIPT, LOCAL_STARTUP_STAGES_DIR, REMOTE_STARTUP_SCRIPT, REMOTE_STARTUP_STAGES_DIR,
)

SANDBOXES = Path(__file__).resolve().parents[2]


class _Recorder:
    def __init__(self):
        self.log = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.log.append((name, args, kwargs))
            return self

        return record


def _base_image_calls():
    base_mod = importlib.import_module("shared.image._base")
    recorder = _Recorder()
    try:
        with (
            patch("modal.Image.from_registry", return_value=recorder),
            patch("shared.app_staging.stage_app_template_into_image", side_effect=lambda image: image),
            patch("shared.app_staging.stage_sandbox_runtime_into_image", side_effect=lambda image: image),
        ):
            importlib.reload(base_mod)
        return recorder.log
    finally:
        importlib.reload(base_mod)


def test_the_stage_directory_is_baked_in_beside_the_script_before_the_tool_commands():
    calls = _base_image_calls()
    staged = [index for index, (name, args, _) in enumerate(calls) if name == "add_local_dir" and args[1] == REMOTE_STARTUP_STAGES_DIR]
    assert len(staged) == 1
    name, args, kwargs = calls[staged[0]]
    assert args == (LOCAL_STARTUP_STAGES_DIR, REMOTE_STARTUP_STAGES_DIR) and kwargs == {"copy": True}
    script = [i for i, (n, a, _) in enumerate(calls) if n == "add_local_file" and a == (LOCAL_STARTUP_SCRIPT, REMOTE_STARTUP_SCRIPT)]
    assert script and script[0] < staged[0]
    first_tool_command = next(i for i, (n, a, _) in enumerate(calls) if n == "run_commands" and a[0].startswith("chmod +x"))
    assert staged[0] < first_tool_command


def test_the_stage_directory_is_a_sibling_of_the_script_in_a_hidden_directory():
    assert REMOTE_STARTUP_SCRIPT == "/root/.startup/startup.sh"
    assert PurePosixPath(REMOTE_STARTUP_STAGES_DIR).parent == PurePosixPath(REMOTE_STARTUP_SCRIPT).parent
    assert PurePosixPath(REMOTE_STARTUP_SCRIPT).parent.name == ".startup"
    assert PurePosixPath(REMOTE_STARTUP_STAGES_DIR).name == "startup.d"


def test_the_stage_scripts_ship_in_the_python_package():
    pyproject = tomllib.loads((SANDBOXES.parent / "pyproject.toml").read_text(encoding="utf-8"))
    assert "startup.d/**/*" in pyproject["tool"]["setuptools"]["package-data"]["shared"]
    assert any(LOCAL_STARTUP_STAGES_DIR.rglob("*.sh"))
