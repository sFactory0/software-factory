"""The sandbox startup grants T3 usage access to claudeAgent and codex unless the operator denied it (ADR 0156).

T3 Code 0.1.15 scans a provider's transcripts only once its instance has usage access. The grant is the block in the
T3 server stage file that sits before the factory defaults. These tests run that block on sample settings.
"""

from __future__ import annotations

from pathlib import Path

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
