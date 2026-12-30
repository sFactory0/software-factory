"""File, settings, and Antigravity helpers for the Provider Plan interpreter.

The Antigravity writer lives beside ``provider_setup.py`` so both files stay small enough for the
image and snapshot refresh payload. It has no credential values of its own: tokens arrive in the
``ANTIGRAVITY_TOKENS`` environment variable and are written only under the sandbox home.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any


def _secure_write(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.chmod(mode)
    temporary.replace(path)


def _json(value: Any) -> str:
    return json.dumps(value, indent=2) + "\n"


def _put_instance(settings: dict[str, Any], instance_id: str, instance: dict[str, Any]) -> None:
    """Write one provider instance, keeping the saved fields this instance does not set.

    T3 Code scans a provider's transcripts only with usage access, which the Factory collects (ADR 0156). So every
    instance the plan writes is allowed it, unless the operator has denied it in T3 Code.
    """
    saved = settings["providerInstances"].get(instance_id)
    saved = saved if isinstance(saved, dict) else {}
    usage = "denied" if saved.get("usageAccess") == "denied" else "allowed"
    settings["providerInstances"][instance_id] = {**saved, **instance, "usageAccess": usage}


def _client_id(entry: dict[str, Any], existing: dict[str, Any], env: dict[str, str]) -> str:
    return (
        str(entry.get("client_id") or "")
        or env.get("ANTIGRAVITY_CLIENT_ID", "")
        or env.get("GOOGLE_CLIENT_ID", "")
        or str(existing.get("client_id") or "")
        or "dummy-client-id.apps.googleusercontent.com"
    )


def _client_secret(entry: dict[str, Any], existing: dict[str, Any], env: dict[str, str]) -> str:
    return (
        str(entry.get("client_secret") or "")
        or env.get("ANTIGRAVITY_CLIENT_SECRET", "")
        or env.get("GOOGLE_CLIENT_SECRET", "")
        or str(existing.get("client_secret") or "")
        or "dummy-client-secret"
    )


def _antigravity_entries(env: dict[str, str]) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(env.get("ANTIGRAVITY_TOKENS", "[]"))
    except ValueError:
        return []
    if not isinstance(parsed, list):
        return []
    entries: list[dict[str, Any]] = []
    for index, raw in enumerate(parsed):
        if isinstance(raw, dict):
            name = str(raw.get("name") or f"Account {index + 1}")
            token = str(raw.get("token") or raw.get("refresh_token") or "")
        elif isinstance(raw, str):
            name, token = f"Account {index + 1}", raw
        else:
            continue
        if not token:
            continue
        slug = re.sub(r"[^a-zA-Z0-9_-]", "-", name.lower().strip()).strip("-") or f"acc{index + 1}"
        instance_id = (
            (raw.get("instance_id") if isinstance(raw, dict) else None)
            or ("antigravity" if index == 0 else f"antigravity-{slug}")
        )
        entries.append({
            "instance_id": instance_id,
            "name": name,
            "slug": slug,
            "token": token,
            "primary": index == 0,
            "client_id": raw.get("client_id") if isinstance(raw, dict) else None,
            "client_secret": raw.get("client_secret") if isinstance(raw, dict) else None,
        })
    return entries


def _write_antigravity(plan: dict[str, Any], settings: dict[str, Any], env: dict[str, str], home: Path, t3_base: Path) -> None:
    entries = _antigravity_entries(env)
    if not entries:
        return
    t3_cache_dir = t3_base / "caches"
    t3_cache_dir.mkdir(parents=True, exist_ok=True, mode=0o755)
    for entry in entries:
        instance_id = str(entry["instance_id"])
        display_name = str(entry["name"])
        slug = str(entry["slug"])
        token = str(entry["token"])
        t3_hash = hashlib.sha256(instance_id.encode("utf-8")).hexdigest()
        target_dirs = [t3_base / "userdata" / "providers" / "antigravity" / t3_hash / "antigravity-acp"]
        if entry["primary"]:
            target_dirs.append(home / ".gemini" / "antigravity-acp")
        existing: dict[str, Any] = {}
        for directory in [*target_dirs, home / ".gemini" / "antigravity-acp"]:
            candidate = directory / "acp_token.json"
            if candidate.is_file():
                try:
                    data = json.loads(candidate.read_text(encoding="utf-8"))
                    if data.get("client_id") and data.get("client_id") != "dummy-client-id.apps.googleusercontent.com":
                        existing = data
                        break
                except (ValueError, OSError):
                    continue
        client_id = _client_id(entry, existing, env)
        client_secret = _client_secret(entry, existing, env)
        acp_token = {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": token,
            "token_uri": "https://oauth2.googleapis.com/token",
            "scopes": [
                "https://www.googleapis.com/auth/cloud-platform",
                "https://www.googleapis.com/auth/userinfo.email",
                "https://www.googleapis.com/auth/aicode",
            ],
        }
        oauth = {
            "token": {
                "access_token": "placeholder",
                "token_type": "Bearer",
                "refresh_token": token,
                "expiry": "2020-01-01T00:00:00Z",
            },
            "auth_method": "consumer",
        }
        profile_dir = home / ".gemini" / "antigravity-cli" / "profiles"
        profile_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        _secure_write(profile_dir / slug, _json(oauth))
        if entry["primary"]:
            _secure_write(home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token", _json(oauth))
        for directory in target_dirs:
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            _secure_write(directory / "acp_token.json", _json(acp_token))
            _secure_write(directory / "settings.json", _json({"auth": {"type": "oauth-personal"}}))
            _secure_write(directory / "antigravity-oauth-token", _json(oauth))
            cache = directory / "cache"
            cache.mkdir(parents=True, exist_ok=True, mode=0o700)
            _secure_write(cache / "acp-auth-state.json", json.dumps({"methodId": "oauth-personal"}))
            _secure_write(cache / "onboarding.json", json.dumps({
                "consumerOnboardingComplete": False,
                "enterpriseOnboardingComplete": False,
                "onboardingComplete": False,
            }))
        _put_instance(settings, instance_id, {"driver": "antigravity", "displayName": display_name, "enabled": True})
        models = [{
            "slug": "gemini-helium",
            "name": "Gemini Helium",
            "isCustom": False,
            "isDefault": True,
            "aliases": [f"{instance_id}-default"],
            "capabilities": {
                "optionDescriptors": [{
                    "id": "thought_level",
                    "label": "Thinking Level",
                    "type": "select",
                    "options": [
                        {"id": "low", "label": "Low"},
                        {"id": "medium", "label": "Medium"},
                        {"id": "high", "label": "High"},
                        {"id": "xhigh", "label": "Extra"},
                    ],
                    "currentValue": "xhigh",
                    "role": "reasoning",
                }],
            },
        }]
        cache_data = {
            "displayName": display_name,
            "showInteractionModeToggle": False,
            "supportedRuntimeModes": ["approval-required", "auto-accept-edits", "auto", "full-access"],
            "enabled": True,
            "installed": True,
            "version": "1.5.29",
            "status": "ready",
            "auth": {"status": "authenticated", "type": "oauth-personal", "label": "Google account"},
            "setup": {"canAuthenticate": True, "canInstall": True},
            "checkedAt": "2026-10-27T12:00:00.000Z",
            "models": models,
            "slashCommands": [],
            "skills": [],
            "supportsConversationRollback": True,
            "supportsTextGeneration": True,
            "instanceId": instance_id,
            "driver": "antigravity",
        }
        _secure_write(t3_cache_dir / f"{instance_id}.json", _json(cache_data), mode=0o644)
