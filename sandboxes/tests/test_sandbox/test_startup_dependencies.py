"""Run the real startup dependency-install block with package-manager stand-ins."""

import os
from pathlib import Path
import subprocess

import pytest


STARTUP = Path(__file__).resolve().parents[2] / "shared" / "startup.sh"


@pytest.mark.parametrize("manager", ["pnpm", "npm"])
@pytest.mark.parametrize("options", [None, "--trace-warnings --max-old-space-size=2048"])
def test_dependency_install_has_heap_headroom_without_changing_service_options(tmp_path, manager, options):
    (tmp_path / ("pnpm-lock.yaml" if manager == "pnpm" else "package.json")).touch()
    binary = tmp_path / manager
    binary.write_text('#!/bin/sh\nprintf "%s" "$NODE_OPTIONS" > install-options\n')
    binary.chmod(0o755)
    source = STARTUP.read_text().split("# 3. Install dependencies if package manifest exists\n", 1)[1]
    source = source.split("# 4. Keep the sandbox alive", 1)[0]
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "ENABLE_MODAL": "0", "RESUME_SNAPSHOT": "0"}
    env.pop("NODE_OPTIONS", None)
    if options is not None:
        env["NODE_OPTIONS"] = options
    result = subprocess.run(
        ["bash", "-euc", source + '\nprintf "%s" "${NODE_OPTIONS-}" > service-options\n'],
        cwd=tmp_path, env=env, capture_output=True, text=True, check=True,
    )
    assert result.stderr == ""
    assert (tmp_path / "install-options").read_text() == "--max-old-space-size=4096" + (f" {options}" if options else "")
    assert (tmp_path / "service-options").read_text() == (options or "")


def test_snapshot_resume_skips_dependency_install(tmp_path):
    (tmp_path / "pnpm-lock.yaml").touch()
    binary = tmp_path / "pnpm"
    binary.write_text('#!/bin/sh\nexit 134\n')
    binary.chmod(0o755)
    source = STARTUP.read_text().split("# 3. Install dependencies if package manifest exists\n", 1)[1]
    source = source.split("# 4. Keep the sandbox alive", 1)[0]
    result = subprocess.run(
        ["bash", "-euc", source], cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "RESUME_SNAPSHOT": "1"},
        capture_output=True, text=True, check=True,
    )
    assert "skipping git clone and package installation" in result.stdout
