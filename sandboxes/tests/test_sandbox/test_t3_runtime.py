"""T3 delegation defaults survive history/snapshot hydration without touching profiles."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import MagicMock, patch

import pytest

from shared.t3_runtime import install_t3_runtime
from shared.t3_runtime.settings import DEFAULTS, apply_defaults, main

RESOURCES = Path(__file__).resolve().parents[2] / "shared" / "t3_runtime"


def test_defaults_preserve_user_settings_and_null_disable(tmp_path):
    state = tmp_path / "userdata" / "settings.json"
    state.parent.mkdir()
    original = {"defaultModelSelection": {"instanceId": "codex", "model": "gpt-6.1-sol"},
                "providerInstances": {"claudeAgent": {"config": {"apiKey": "fixture"}}},
                "delegationFallbackModelSelection": None}
    state.write_text(json.dumps(original))
    state.chmod(0o600)
    assert apply_defaults(tmp_path)
    expected = {**original, "delegationDefaultModelSelection": DEFAULTS["delegationDefaultModelSelection"]}
    assert json.loads(state.read_text()) == expected
    assert state.stat().st_mode & 0o777 == 0o600
    before = state.read_bytes()
    assert not apply_defaults(tmp_path)
    assert state.read_bytes() == before


def test_explicit_selections_and_invalid_json_are_not_overwritten(tmp_path):
    state = tmp_path / "userdata" / "settings.json"
    state.parent.mkdir()
    original = {key: None for key in DEFAULTS}
    state.write_text(json.dumps(original))
    assert not apply_defaults(tmp_path)
    state.write_text("invalid JSON")
    with pytest.raises(ValueError):
        apply_defaults(tmp_path)
    assert state.read_text() == "invalid JSON"


@pytest.mark.parametrize("base_flag", ["environment", "separate", "equals"])
def test_applies_after_hydration_and_before_server_exec(tmp_path, monkeypatch, base_flag):
    # The old snapshot's startup script can hydrate first; the runtime entrypoint merges last.
    arguments = ["serve"]
    if base_flag == "environment":
        monkeypatch.setenv("T3CODE_HOME", str(tmp_path))
    elif base_flag == "separate":
        arguments += ["--base-dir", str(tmp_path)]
    else:
        arguments += [f"--base-dir={tmp_path}"]
    with patch("os.execv") as execute:
        main(["/opt/t3/t3.bin", *arguments])
        assert json.loads((tmp_path / "userdata/settings.json").read_text()) == DEFAULTS
        execute.assert_called_once_with("/opt/t3/t3.bin", ["/opt/t3/t3.bin", *arguments])


def test_non_server_commands_do_not_change_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path))
    with patch("os.execv"):
        main(["/opt/t3/t3.bin", "browser", "setup"])
    assert not (tmp_path / "userdata").exists()


def test_image_installer_stages_sources_and_builds_before_launch():
    image = MagicMock()
    image.apt_install.return_value = image
    installed = install_t3_runtime(image)
    image.apt_install.assert_called_once_with("xz-utils")
    assert image.add_local_dir.call_args.kwargs["copy"] is True
    image.add_local_dir.return_value.run_commands.assert_called_once_with(
        "bash /opt/factory-t3-build/build.sh /opt/t3", "ln -sf /opt/t3/t3 /usr/local/bin/t3",
    )
    assert installed is image.add_local_dir.return_value.run_commands.return_value


def test_unchanged_snapshot_build_is_reused_and_corrupt_binary_rebuilds(tmp_path):
    inputs = [RESOURCES / name for name in ("manifest.json", "runtime.patch", "settings.py", "build.sh")]
    digest = hashlib.sha256(b"".join(path.read_bytes() for path in inputs)).hexdigest()
    files = {}
    for name in ("t3", "t3.bin", "factory-settings.py"):
        path = tmp_path / name
        path.write_bytes(b"fixture-runtime")
        files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    binary = tmp_path / "t3.bin"
    (tmp_path / "factory-build.json").write_text(json.dumps({
        "input_sha256": digest, "files": files,
    }))
    # Any attempt to fetch/rebuild is intercepted, so this test never contacts the network.
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    curl = fake_bin / "curl"
    curl.write_text("#!/bin/sh\nexit 77\n")
    curl.chmod(0o755)
    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}"}
    command = ["bash", str(RESOURCES / "build.sh"), str(tmp_path)]
    assert subprocess.run(command, env=env, capture_output=True).returncode == 0
    binary.write_bytes(b"changed-by-updater")
    assert subprocess.run(command, env=env, capture_output=True).returncode == 77
