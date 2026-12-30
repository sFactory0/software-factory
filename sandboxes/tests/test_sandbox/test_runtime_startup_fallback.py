"""The inline startup fallback gates Codex and Claude on an attached Sign-in, not runtime installation alone.

Older images and snapshots without the Provider Plan interpreter keep this fallback in `20-t3-server.sh`
and `setup.sh`. It must both honor a current Provider Plan's attachment result and, without a plan, look
for a profile or home attached to the launch. Disabled Codex and Claude instances also lose their favorites.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import pytest

SANDBOXES = Path(__file__).resolve().parents[2]
SCRIPTS = (
    SANDBOXES / "shared/startup.d/services/20-t3-server.sh",
    SANDBOXES / "scripts/setup.sh",
)
ENV_KEYS = (
    "CLAUDE_RUNTIME_INSTALLED", "CODEX_RUNTIME_INSTALLED",
    "CLAUDE_PROFILE", "CLAUDE_CONFIG_DIR", "CODEX_PROFILE", "CODEX_HOME",
    "FACTORY_PROVIDER_PLAN_B64",
)


def _block(path: Path, start: str, end: str) -> str:
    text = path.read_text(encoding="utf-8")
    assert text.count(start) == 1 and text.count(end) == 1, path
    return text[text.index(start):text.index(end)]


def _apply_runtime(script: Path, settings: dict, monkeypatch, **env: str) -> dict:
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    block = _block(script, "def _runtime_attached(", "# T3 Code 0.1.15 scans provider transcripts")
    exec(compile(block, str(script), "exec"), {
        "os": os, "settings": settings, "base64": base64, "json": json,
    })
    return settings


def _filter_favorites(script: Path, settings: dict) -> dict:
    block = _block(script, "# T3 Code 0.1.15 Favorites view", "if writing_model_entry:")
    exec(compile(block, str(script), "exec"), {"settings": settings})
    return settings


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.name)
def test_runtime_install_alone_leaves_codex_and_claude_disabled_and_overwrites_saved_true(script, monkeypatch):
    settings = {"providerInstances": {
        "claudeAgent": {"driver": "claudeAgent", "enabled": True, "displayName": "Claude"},
        "codex": {"driver": "codex", "enabled": True, "displayName": "Codex"},
        "codex-work": {"driver": "codex", "enabled": True},
    }}

    result = _apply_runtime(
        script, settings, monkeypatch,
        CLAUDE_RUNTIME_INSTALLED="1", CODEX_RUNTIME_INSTALLED="1",
    )

    assert result["providerInstances"]["claudeAgent"]["enabled"] is False
    assert result["providerInstances"]["codex"]["enabled"] is False
    assert result["providerInstances"]["codex"]["displayName"] == "Codex"
    assert result["providerInstances"]["codex-work"]["enabled"] is False


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.name)
@pytest.mark.parametrize("provider", ["codex", "claude"])
def test_legacy_profile_or_home_attaches_the_runtime_without_a_provider_plan(script, provider, monkeypatch):
    profile_key = "CODEX_PROFILE" if provider == "codex" else "CLAUDE_PROFILE"
    home_key = "CODEX_HOME" if provider == "codex" else "CLAUDE_CONFIG_DIR"
    runtime_key = "CODEX_RUNTIME_INSTALLED" if provider == "codex" else "CLAUDE_RUNTIME_INSTALLED"
    instance = "codex" if provider == "codex" else "claudeAgent"
    settings = {"providerInstances": {instance: {"driver": instance, "enabled": False}}}

    attached = _apply_runtime(
        script, {"providerInstances": {"codex": {"driver": "codex", "enabled": False},
                                       "claudeAgent": {"driver": "claudeAgent", "enabled": False}}},
        monkeypatch, **{runtime_key: "1", profile_key if provider == "codex" else home_key: "attached"},
    )
    assert attached["providerInstances"][instance]["enabled"] is True

    _apply_runtime(script, settings, monkeypatch, **{runtime_key: "1"})
    assert settings["providerInstances"][instance]["enabled"] is False


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.name)
def test_provider_plan_enabled_flag_wins_without_the_plan_interpreter(script, monkeypatch):
    plan = {"providers": {"codex": {"enabled": True}, "claude": {"enabled": False}}}
    encoded = base64.b64encode(json.dumps(plan).encode()).decode()
    settings = {"providerInstances": {
        "codex": {"driver": "codex", "enabled": False},
        "claudeAgent": {"driver": "claudeAgent", "enabled": True},
    }}

    result = _apply_runtime(
        script, settings, monkeypatch,
        CLAUDE_RUNTIME_INSTALLED="1", CODEX_RUNTIME_INSTALLED="1",
        CLAUDE_PROFILE="C", FACTORY_PROVIDER_PLAN_B64=encoded,
    )

    assert result["providerInstances"]["codex"]["enabled"] is True
    assert result["providerInstances"]["claudeAgent"]["enabled"] is False


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.name)
def test_favorites_for_disabled_codex_and_claude_instances_are_filtered(script):
    settings = {
        "providerInstances": {
            "codex": {"driver": "codex", "enabled": False},
            "claudeAgent": {"driver": "claudeAgent", "enabled": False},
            "codex-work": {"driver": "codex", "enabled": False},
            "opencode": {"driver": "opencode", "enabled": False},
        },
        "favorites": [
            {"provider": "codex", "model": "m-codex"},
            {"provider": "claudeAgent", "model": "m-claude"},
            {"provider": "codex-work", "model": "m-codex-work"},
            {"provider": "opencode", "model": "m-opencode"},
            {"provider": "antigravity", "model": "m-antigravity"},
        ],
    }

    result = _filter_favorites(script, settings)

    assert result["favorites"] == [
        {"provider": "opencode", "model": "m-opencode"},
        {"provider": "antigravity", "model": "m-antigravity"},
    ]
