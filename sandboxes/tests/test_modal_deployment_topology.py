"""Modal reimports definitions remotely; their dependency graphs must retain the same shape."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize(("module", "snapshot"), [
    ("sandbox.deployment_function", False),
    ("sandbox.function", False),
    ("sandbox.function", True),
])
def test_local_and_remote_secret_dependency_shape_matches(module, snapshot):
    script = '''import os, sys
from unittest.mock import patch
import modal
modal.is_local = lambda: sys.argv[1] == "local"
os.environ["ALLOW_DIRTY_DEPLOY"] = "1"
os.environ["WEB_UI_USERNAME"] = "test-user"
os.environ["WEB_UI_PASSWORD"] = "test-password"
os.environ.pop("FACTORY_CONFIG_SECRET", None)
if sys.argv[3] == "snapshot":
    os.environ["FACTORY_CONFIG_SECRET"] = "test-snapshot"
with patch("sandbox.deployments._configuration.bootstrap_configuration", return_value={"MODAL_TOKEN_ID": "test-id", "MODAL_TOKEN_SECRET": "test-secret"}):
    definition = __import__(sys.argv[2], fromlist=["fastapi_app"])
    print(len(definition.fastapi_app._deps_()))
'''
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "PYTHONPATH": str(root / "sandboxes")}
    counts = []
    for mode in ("local", "remote"):
        result = subprocess.run([sys.executable, "-c", script, mode, module, "snapshot" if snapshot else "default"],
            cwd=root, env=env, capture_output=True, text=True, timeout=30, check=True)
        counts.append(int(result.stdout.strip()))
    assert counts[0] == counts[1], f"{module}: local dependencies={counts[0]}, remote dependencies={counts[1]}"
