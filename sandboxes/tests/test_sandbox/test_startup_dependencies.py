"""The shared repository bootstrap keeps heap headroom without mutating service options."""

import os
from pathlib import Path
import subprocess
import sys

import pytest
from startup_support import inlined_startup


STARTUP = inlined_startup()
BOOTSTRAP = Path(__file__).resolve().parents[2] / "shared" / "repo_bootstrap.py"


@pytest.mark.parametrize("manager", ["pnpm", "npm"])
@pytest.mark.parametrize(
    "options", [None, "--trace-warnings --max-old-space-size=2048"]
)
def test_dependency_install_has_heap_headroom_without_changing_service_options(
    tmp_path, manager, options
):
    (tmp_path / ("pnpm-lock.yaml" if manager == "pnpm" else "package.json")).touch()
    binary = tmp_path / manager
    binary.write_text(
        '#!/bin/sh\n'
        'printf "%s" "$NODE_OPTIONS" > install-options\n'
        'printf "%s" "${npm_config_manage_package_manager_versions-}" > install-version-switch\n'
    )
    binary.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "ENABLE_MODAL": "0",
        "RESUME_SNAPSHOT": "0",
    }
    env.pop("NODE_OPTIONS", None)
    env.pop("npm_config_manage_package_manager_versions", None)
    if options is not None:
        env["NODE_OPTIONS"] = options
    script = (
        f"{sys.executable} {BOOTSTRAP} --directory {tmp_path} && "
        f'printf "%s" "${{NODE_OPTIONS-}}" > service-options'
    )
    result = subprocess.run(
        ["bash", "-euc", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stderr == ""
    assert (tmp_path / "install-options").read_text() == (
        "--max-old-space-size=4096" + (f" {options}" if options else "")
    )
    expected_switch = "false" if manager == "pnpm" else ""
    assert (tmp_path / "install-version-switch").read_text() == expected_switch
    assert (tmp_path / "service-options").read_text() == (options or "")


def test_broken_node_dependencies_abort_development_startup(tmp_path):
    (tmp_path / "package.json").write_text("{}\n")
    binary = tmp_path / "npm"
    binary.write_text("#!/bin/sh\necho 'npm: install failed' >&2\nexit 1\n")
    binary.chmod(0o755)
    bootstrap = tmp_path / "repo-bootstrap"
    bootstrap.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{BOOTSTRAP}" "$@"\n')
    bootstrap.chmod(0o755)
    source = STARTUP.read_text().split(
        "# 3. Install dependencies if package manifest exists\n", 1
    )[1]
    source = source.split("# 4. Keep the sandbox alive", 1)[0]
    result = subprocess.run(
        ["bash", "-euc", source],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "RESUME_SNAPSHOT": "0",
            "TARGET_DIR": str(tmp_path),
            "ENABLE_MODAL": "0",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "dependency installation failed" in result.stderr


def test_python_dependencies_require_modal_and_a_gated_failure_aborts(tmp_path):
    (tmp_path / "requirements.txt").write_text("not-a-real-package\n")
    called = tmp_path / "uv-called"
    binary = tmp_path / "uv"
    binary.write_text(f"#!/bin/sh\ntouch {called}\nexit 1\n")
    binary.chmod(0o755)
    bootstrap = tmp_path / "repo-bootstrap"
    bootstrap.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{BOOTSTRAP}" "$@"\n')
    bootstrap.chmod(0o755)
    source = STARTUP.read_text().split(
        "# 3. Install dependencies if package manifest exists\n", 1
    )[1]
    source = source.split("# 4. Keep the sandbox alive", 1)[0]
    command = ["bash", "-euc", source]
    environment = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "RESUME_SNAPSHOT": "0",
        "TARGET_DIR": str(tmp_path),
    }

    without_modal = subprocess.run(
        command,
        cwd=tmp_path,
        env={**environment, "ENABLE_MODAL": "0"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert without_modal.returncode == 0
    assert not called.exists()

    with_modal = subprocess.run(
        command,
        cwd=tmp_path,
        env={**environment, "ENABLE_MODAL": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert called.exists()
    assert with_modal.returncode != 0
    assert "dependency installation failed" in with_modal.stderr


def test_snapshot_resume_skips_dependency_install(tmp_path):
    (tmp_path / "pnpm-lock.yaml").touch()
    binary = tmp_path / "pnpm"
    binary.write_text("#!/bin/sh\nexit 134\n")
    binary.chmod(0o755)
    source = STARTUP.read_text().split(
        "# 3. Install dependencies if package manifest exists\n", 1
    )[1]
    source = source.split("# 4. Keep the sandbox alive", 1)[0]
    result = subprocess.run(
        ["bash", "-euc", source],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "RESUME_SNAPSHOT": "1",
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert "skipping git clone and package installation" in result.stdout
