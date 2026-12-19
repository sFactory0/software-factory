"""Shared repository bootstrap declaration and host-image agreement."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from shared import repo_bootstrap
from shared.image import NODE_MAJOR, PNPM_VERSION, PYTHON_VERSION

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "sandboxes/automation-runtime/Dockerfile"
DOCKERIGNORE = ROOT / "sandboxes/automation-runtime/Dockerfile.dockerignore"


def test_plan_comes_from_the_shared_declaration():
    assert [row.name for row in repo_bootstrap.PLAN] == ["pnpm", "npm", "python"]
    assert repo_bootstrap.PLAN[0].argv == ("pnpm", "install")
    assert repo_bootstrap.PLAN[1].argv == ("npm", "install")
    assert repo_bootstrap.PLAN[2].argv[0:2] == ("uv", "pip")
    assert ".venv/bin/python" in repo_bootstrap.PLAN[2].argv


def test_plan_selects_pnpm_over_npm_and_python_into_a_venv(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    (tmp_path / "pnpm-lock.yaml").write_text("")
    assert [row.name for row in repo_bootstrap.plan_for(tmp_path)] == ["pnpm"]

    (tmp_path / "pnpm-lock.yaml").unlink()
    (tmp_path / "package.json").unlink()
    (tmp_path / "requirements.txt").write_text("fastapi\n")
    assert repo_bootstrap.plan_for(tmp_path) == []
    assert [
        row.name for row in repo_bootstrap.plan_for(tmp_path, include=("python",))
    ] == ["python"]

    (tmp_path / "requirements.txt").unlink()
    assert repo_bootstrap.plan_for(tmp_path, include=("python",)) == []


def test_cli_runs_the_selected_commands_through_their_real_executables(
    tmp_path, monkeypatch
):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "requirements.txt").write_text("fastapi\n")
    logs = tmp_path / "commands.log"
    binaries = tmp_path / "bin"
    binaries.mkdir()
    script = binaries / "uv"
    script.write_text(
        "#!/bin/sh\n"
        f'echo "uv $*" >> {logs}\n'
        'if [ "$1" = venv ]; then mkdir -p .venv/bin; : > .venv/bin/python; fi\n',
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binaries}{os.pathsep}{os.environ.get('PATH', '')}")

    assert repo_bootstrap.run(root, include=("python",)) == 0

    commands = logs.read_text().splitlines()
    assert commands == [
        "uv venv --seed .venv",
        "uv pip install --python .venv/bin/python -r requirements.txt",
    ]


def _write_fake_tool(binaries: Path, name: str, logs: Path) -> None:
    script = binaries / name
    extra = (
        'if [ "$1" = venv ]; then mkdir -p .venv/bin; : > .venv/bin/python; fi\n'
        if name == "uv"
        else ""
    )
    script.write_text(
        f'#!/bin/sh\necho "{name} $*" >> {logs}\n{extra}',
        encoding="utf-8",
    )
    script.chmod(0o755)


@pytest.mark.parametrize(
    ("markers", "include", "expected"),
    [
        (("package.json",), (), ["npm install"]),
        (("package.json", "pnpm-lock.yaml"), (), ["pnpm install"]),
        (("requirements.txt",), (), []),
        (
            ("requirements.txt",),
            ("python",),
            [
                "uv venv --seed .venv",
                "uv pip install --python .venv/bin/python -r requirements.txt",
            ],
        ),
        (
            ("package.json", "requirements.txt"),
            ("python",),
            [
                "npm install",
                "uv venv --seed .venv",
                "uv pip install --python .venv/bin/python -r requirements.txt",
            ],
        ),
    ],
)
def test_cli_runs_the_shared_plan_for_each_marker_file(
    tmp_path, monkeypatch, markers, include, expected
):
    root = tmp_path / "repo"
    root.mkdir()
    for marker in markers:
        (root / marker).write_text("{}\n" if marker == "package.json" else "")
    logs = tmp_path / "commands.log"
    binaries = tmp_path / "bin"
    binaries.mkdir()
    for name in ("pnpm", "npm", "uv"):
        _write_fake_tool(binaries, name, logs)
    monkeypatch.setenv("PATH", f"{binaries}{os.pathsep}{os.environ.get('PATH', '')}")

    args = ["--directory", str(root)]
    for name in include:
        args.extend(["--include", name])
    assert repo_bootstrap.main(args) == 0

    commands = logs.read_text().splitlines() if logs.exists() else []
    assert commands == expected
    assert (root / ".venv" / "bin" / "python").exists() is ("python" in include)


def test_automation_runtime_image_declares_the_same_tooling_pins():
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    node = re.search(r"^ARG NODE_MAJOR=(.+)$", dockerfile, re.MULTILINE)
    pnpm = re.search(r"^ARG PNPM_VERSION=(.+)$", dockerfile, re.MULTILINE)
    python = re.search(r"^ARG PYTHON_VERSION=(.+)$", dockerfile, re.MULTILINE)

    assert node is not None and int(node.group(1)) == NODE_MAJOR
    assert pnpm is not None and pnpm.group(1) == PNPM_VERSION
    assert python is not None and python.group(1) == PYTHON_VERSION
    assert "FROM node:${NODE_MAJOR}-bookworm-slim AS node" in dockerfile
    assert "FROM python:${PYTHON_VERSION}-slim-bookworm AS base" in dockerfile
    assert "COPY --from=node /usr/local/bin/node /usr/local/bin/node" in dockerfile
    assert "npm install --global pnpm@${PNPM_VERSION}" in dockerfile
    assert "UV_INSTALL_DIR=/usr/local/bin" in dockerfile
    assert (
        "COPY sandboxes/shared/repo_bootstrap.py /usr/local/bin/repo-bootstrap"
        in dockerfile
    )
    assert "chmod 0755 /usr/local/bin/repo-bootstrap" in dockerfile


def _docker_unavailable(detail: str) -> None:
    """Skip locally; fail when Docker integration is required (CI sets this)."""
    if os.environ.get("REQUIRE_DOCKER_INTEGRATION") == "1":
        pytest.fail(
            "REQUIRE_DOCKER_INTEGRATION=1 but the automation runtime image is "
            "unavailable: " + detail
        )
    pytest.skip(detail)


def _docker_image() -> str:
    docker = shutil.which("docker")
    if docker is None:
        _docker_unavailable("Docker is not installed")
    image = os.environ.get(
        "FACTORY_AUTOMATION_BASE_IMAGE", "factory-automation-runtime:local"
    )
    inspected = subprocess.run(
        [docker, "image", "inspect", image], capture_output=True, text=True
    )
    if inspected.returncode:
        built = subprocess.run(
            [
                docker,
                "build",
                "--target",
                "verification",
                "-f",
                str(DOCKERFILE),
                "-t",
                image,
                str(ROOT),
            ],
            capture_output=True,
            text=True,
            timeout=1800,
        )
        if built.returncode:
            _docker_unavailable(
                "the automation runtime image is unavailable and could not be built: "
                + (built.stderr or built.stdout)[-800:]
            )
    return image


def _docker_run(
    image: str,
    args: list[str],
    *,
    entrypoint: str | None = None,
    workspace: Path | None = None,
    env: dict[str, str] | None = None,
    network: str | None = "none",
):
    command = ["docker", "run", "--rm"]
    if network is not None:
        command.extend(["--network", network])
    if workspace is not None:
        command.extend(["-v", f"{workspace}:/workspace", "-w", "/workspace"])
    for key, value in (env or {}).items():
        command.extend(["-e", f"{key}={value}"])
    if entrypoint is not None:
        command.extend(["--entrypoint", entrypoint])
    return subprocess.run(
        [*command, image, *args], capture_output=True, text=True, timeout=900
    )


@pytest.mark.docker_daemon
def test_the_shipped_runtime_image_runs_bootstrap_and_the_required_tool_preflight(
    tmp_path,
):
    """Docker-gated: the image actually installs pnpm and the Python venv."""
    from sandbox.automation_runtime._docker import RunContainer
    from sandbox.automation_runtime._images import ImageChecker
    from sandbox.automations._models import Task, ToolRequirement

    image = _docker_image()
    runtime = RunContainer(tmp_path, "1" * 32, host_root=tmp_path)
    runtime.prepare()
    repository = runtime.workspace
    (repository / "package.json").write_text(
        '{"name":"fixture","private":true,"packageManager":"pnpm@10.31.0"}\n'
    )
    (repository / "pnpm-lock.yaml").write_text(
        "lockfileVersion: '9.0'\nimporters:\n  .: {}\n"
    )
    (repository / "requirements.txt").write_text("")
    repository.chmod(0o777)
    for row in repository.iterdir():
        row.chmod(0o666)

    version = _docker_run(image, ["--version"], entrypoint="repo-bootstrap")
    assert version.returncode == 0, version.stderr
    assert version.stdout.strip() == f"repo-bootstrap {repo_bootstrap.VERSION}"

    installed = runtime.stage(
        image,
        ["repo-bootstrap", "--directory", "/workspace", "--include", "python"],
        timeout=900,
    )
    assert installed.returncode == 0, installed.stderr
    assert "pnpm install" in installed.stdout
    assert "pnpm v10.31.0" in installed.stdout
    assert "uv pip install into .venv" in installed.stdout

    tools = _docker_run(
        image,
        [
            "-c",
            "test -d /workspace/node_modules && "
            "test -x /workspace/.venv/bin/python && "
            "/workspace/.venv/bin/python -c 'import sys; print(sys.version)'",
        ],
        entrypoint="/bin/sh",
        workspace=repository,
    )
    assert tools.returncode == 0, tools.stderr
    assert tools.stdout.strip()

    digest = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    check = ImageChecker(tmp_path, base_image=image).preflight(
        Task(
            id="issue-tooling",
            name="Issue tooling",
            repo="acme/widgets",
            required_tools=[
                ToolRequirement(name="pnpm", command=["pnpm", "--version"]),
                ToolRequirement(name="npm", command=["npm", "--version"]),
                ToolRequirement(name="uv", command=["uv", "--version"]),
                ToolRequirement(
                    name="repo-bootstrap",
                    command=["repo-bootstrap", "--version"],
                    expected="repo-bootstrap",
                ),
            ],
        ),
        digest,
    )
    assert check["readiness"]["ready"], check["readiness"]["detail"]
