"""`startup.sh` and its `startup.d` stage scripts are baked into the shared image (ADR 0150 decision 5, ADR 0157).

The launcher runs `bash /root/.startup/startup.sh`; the script finds `startup.d` beside itself and refuses to start
without it. A Filesystem Snapshot restores the filesystem it was taken from, so the same paths must exist in the
published environment image.
"""

import tomllib
from pathlib import Path

from shared.image import LOCAL_STARTUP_SCRIPT, LOCAL_STARTUP_STAGES_DIR, REMOTE_STARTUP_SCRIPT, REMOTE_STARTUP_STAGES_DIR
from shared.image._dockerfile import dockerfile

SANDBOXES = Path(__file__).resolve().parents[2]


def test_the_stage_directory_is_baked_in_beside_the_script():
    text = dockerfile()
    script = f"/tmp/factory/shared/{LOCAL_STARTUP_SCRIPT.name} {REMOTE_STARTUP_SCRIPT}"
    stages = f"/tmp/factory/shared/{LOCAL_STARTUP_STAGES_DIR.name}/. {REMOTE_STARTUP_STAGES_DIR}/"
    assert script in text
    assert stages in text
    assert text.index(script) < text.index(stages)


def test_the_stage_scripts_ship_in_the_python_package():
    pyproject = tomllib.loads((SANDBOXES.parent / "pyproject.toml").read_text(encoding="utf-8"))
    assert "startup.d/**/*" in pyproject["tool"]["setuptools"]["package-data"]["shared"]
    assert any(LOCAL_STARTUP_STAGES_DIR.rglob("*.sh"))
