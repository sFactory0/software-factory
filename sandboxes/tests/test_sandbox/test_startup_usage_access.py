"""The sandbox startup grants T3 usage access to claudeAgent and codex unless the operator denied it (ADR 0156).

T3 Code 0.1.15 scans a provider's transcripts only once its instance has usage access. The grant is the block in the
T3 server stage file that sits before the factory defaults. These tests run that block on sample settings.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

STAGE = Path(__file__).resolve().parents[2] / "shared" / "startup.d" / "services" / "20-t3-server.sh"
START = "# T3 Code 0.1.15 scans provider transcripts"
END = 'factory_defaults_path = "/run/factory/t3-defaults.json"'


def _grant_code() -> str:
    text = STAGE.read_text(encoding="utf-8")
    assert text.count(START) == 1 and text.count(END) == 1
    return text[text.index(START): text.index(END)]


def _apply(settings: dict) -> dict:
    exec(compile(_grant_code(), str(STAGE), "exec"), {"settings": settings})
    return settings


def test_the_grant_allows_claude_and_codex_and_leaves_other_providers_alone():
    settings = _apply({"providerInstances": {
        "claudeAgent": {"driver": "claudeAgent", "enabled": True},
        "codex": {"driver": "codex", "enabled": True},
        "opencode": {"driver": "opencode", "enabled": True},
    }})
    assert settings["providerInstances"]["claudeAgent"]["usageAccess"] == "allowed"
    assert settings["providerInstances"]["codex"]["usageAccess"] == "allowed"
    assert "usageAccess" not in settings["providerInstances"]["opencode"]


def test_an_operator_denial_is_kept():
    settings = _apply({"providerInstances": {
        "claudeAgent": {"driver": "claudeAgent", "enabled": True, "usageAccess": "denied"},
        "codex": {"driver": "codex", "enabled": True},
    }})
    assert settings["providerInstances"]["claudeAgent"]["usageAccess"] == "denied"
    assert settings["providerInstances"]["codex"]["usageAccess"] == "allowed"


def test_an_absent_instance_is_not_created():
    settings = _apply({"providerInstances": {"opencode": {"driver": "opencode", "enabled": True}}})
    assert set(settings["providerInstances"]) == {"opencode"}


def test_modal_startup_sources_opencode_env_without_exporting_global_opencode_api_key(tmp_path):
    text = STAGE.read_text(encoding="utf-8")
    start = '    if [ -f /root/.config/opencode/opencode.env ]; then'
    end = '    # New launches carry a secret-free Provider Plan'
    block = text[text.index(start):text.index(end)]
    env_file = tmp_path / "opencode.env"
    env_file.write_text(
        "OPENCODE_GO_API_KEY=primary-key\nEXA_API_KEY=exa-key\nCONTEXT7_API_KEY=context7-key\n",
        encoding="utf-8",
    )
    probe = block.replace("/root/.config/opencode/opencode.env", str(env_file))
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "OPENCODE_GO_API_KEY": "primary-key"}
    run = subprocess.run(
        ["bash", "-c", probe + 'env | grep -E "^(OPENCODE_API_KEY|OPENCODE_GO_API_KEY|EXA_API_KEY|CONTEXT7_API_KEY)=" | sort'],
        capture_output=True, text=True, check=True, env=env,
    )
    assert run.stdout.splitlines() == [
        "CONTEXT7_API_KEY=context7-key",
        "EXA_API_KEY=exa-key",
        "OPENCODE_GO_API_KEY=primary-key",
    ]
    openshell = STAGE.parents[2] / "openshell-startup.sh"
    assert "OPENCODE_API_KEY" not in openshell.read_text(encoding="utf-8")
