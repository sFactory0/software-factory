"""Agreement test: the Factory Backend image installs every runtime dependency in `pyproject.toml`."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "sandboxes/Dockerfile"
PYPROJECT = ROOT / "pyproject.toml"


def _runtime_pip_requirements() -> list[str]:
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
    assert len(blocks) == 1, "expected one multi-line runtime pip install block in sandboxes/Dockerfile"
    return re.findall(r'"([^"]+)"', "\n".join(blocks[0][1:]))


def test_backend_image_installs_every_pyproject_runtime_dependency():
    with PYPROJECT.open("rb") as handle:
        declared = tomllib.load(handle)["project"]["dependencies"]
    installed = _runtime_pip_requirements()
    assert len(installed) == len(set(installed)), f"duplicate Dockerfile requirements: {installed}"
    assert set(installed) == set(declared), {
        "missing_from_dockerfile": sorted(set(declared) - set(installed)),
        "extra_in_dockerfile": sorted(set(installed) - set(declared)),
    }
