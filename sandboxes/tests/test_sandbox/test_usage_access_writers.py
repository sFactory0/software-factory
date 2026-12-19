"""Every writer of T3 provider instances grants usage access unless the operator denied it (ADR 0156, ADR 0150 amendment).

T3 Code 0.1.15 scans a provider's transcripts only once its instance has usage access, and the Factory collects that
usage. The Provider Plan interpreter grants every instance it writes (test_provider_setup.py). The startup fallback
(test_startup_usage_access.py), the operator setup script and the automation runtime grant claudeAgent and codex, the
instances they write. Each keeps an operator denial.
These tests run the real code on sample settings.
"""

from __future__ import annotations

from pathlib import Path

from sandbox.automation_runtime._credentials import RuntimeCredentials

REPO = Path(__file__).resolve().parents[3]
SETUP = REPO / "sandboxes" / "scripts" / "setup.sh"
START = "# T3 Code 0.1.15 scans provider transcripts"
END = 'factory_defaults_path = "/run/factory/t3-defaults.json"'


def _setup_grant_code() -> str:
    text = SETUP.read_text(encoding="utf-8")
    assert text.count(START) == 1 and text.count(END) == 1
    return text[text.index(START): text.index(END)]


def _apply_setup_grant(settings: dict) -> dict:
    exec(compile(_setup_grant_code(), str(SETUP), "exec"), {"settings": settings})
    return settings


def test_setup_grants_claude_and_codex_and_leaves_opencode_alone():
    settings = _apply_setup_grant({"providerInstances": {
        "claudeAgent": {"driver": "claudeAgent", "enabled": True},
        "codex": {"driver": "codex", "enabled": True},
        "opencode": {"driver": "opencode", "enabled": True},
    }})
    instances = settings["providerInstances"]
    assert instances["claudeAgent"]["usageAccess"] == "allowed"
    assert instances["codex"]["usageAccess"] == "allowed"
    assert "usageAccess" not in instances["opencode"]


def test_setup_keeps_an_operator_denial():
    settings = _apply_setup_grant({"providerInstances": {
        "claudeAgent": {"driver": "claudeAgent", "enabled": True, "usageAccess": "denied"},
    }})
    assert settings["providerInstances"]["claudeAgent"]["usageAccess"] == "denied"


def test_setup_does_not_create_a_missing_instance():
    settings = _apply_setup_grant({"providerInstances": {}})
    assert settings["providerInstances"] == {}


def test_automation_claude_and_codex_instances_carry_usage_access():
    claude = RuntimeCredentials._instance_config(None, "claude", "claude-a", "signin-a")
    codex = RuntimeCredentials._instance_config(None, "codex", "codex-a", "signin-a")
    assert claude["driver"] == "claudeAgent" and claude["usageAccess"] == "allowed"
    assert codex["driver"] == "codex" and codex["usageAccess"] == "allowed"


def test_automation_antigravity_and_opencode_instances_get_no_usage_grant():
    antigravity = RuntimeCredentials._instance_config(None, "antigravity", "antigravity-a", "signin-a")
    opencode = RuntimeCredentials._instance_config(None, "opencode", "opencode", "opencode")
    assert "usageAccess" not in antigravity and "usageAccess" not in opencode
