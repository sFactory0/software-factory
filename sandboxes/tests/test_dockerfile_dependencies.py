"""Agreement test: the Factory Backend image installs every runtime and docs dependency in `pyproject.toml`."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "sandboxes/Dockerfile"
PYPROJECT = ROOT / "pyproject.toml"


def _pip_blocks() -> list[list[str]]:
    lines = DOCKERFILE.read_text(encoding="utf-8").splitlines()
    blocks: list[list[str]] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.strip().startswith("RUN pip install --no-cache-dir") and line.rstrip().endswith("\\"):
            block: list[str] = []
            while lines[index].rstrip().endswith("\\"):
                block.append(lines[index].rstrip()[:-1])
                index += 1
            block.append(lines[index])
            blocks.append(block)
        index += 1
    return blocks


def _requirements(block: list[str]) -> list[str]:
    return re.findall(r'"([^"]+)"', "\n".join(block[1:]))


def test_backend_image_installs_every_pyproject_runtime_and_docs_dependency():
    with PYPROJECT.open("rb") as handle:
        project = tomllib.load(handle)["project"]
    runtime = project["dependencies"]
    docs = project["optional-dependencies"]["docs"]
    blocks = _pip_blocks()
    installed = [_requirements(block) for block in blocks]
    assert len(installed) == 2, "expected runtime and docs pip install blocks in sandboxes/Dockerfile"
    runtime_block, docs_block = installed
    assert len(runtime_block) == len(set(runtime_block)), f"duplicate Dockerfile requirements: {runtime_block}"
    assert len(docs_block) == len(set(docs_block)), f"duplicate Dockerfile requirements: {docs_block}"
    assert set(runtime_block) == set(runtime), {
        "missing_from_dockerfile": sorted(set(runtime) - set(runtime_block)),
        "extra_in_dockerfile": sorted(set(runtime_block) - set(runtime)),
    }
    assert set(docs_block) == set(docs), {
        "missing_from_dockerfile": sorted(set(docs) - set(docs_block)),
        "extra_in_dockerfile": sorted(set(docs_block) - set(docs)),
    }


def test_docs_toolchain_is_installed_in_the_backend_base_stage():
    text = DOCKERFILE.read_text(encoding="utf-8")
    base = text.split("FROM python:3.12-slim AS backend-base", 1)[1].split("FROM backend-base AS api", 1)[0]
    for package in ("zensical", "mkdocs", "mkdocs-material", "pymdown-extensions"):
        assert f'"{package}' in base, f"backend-base does not install docs toolchain package {package}"
    assert "FROM backend-base AS api" in text
    assert "pip install --no-cache-dir --no-deps /app" in base
