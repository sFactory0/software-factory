#!/usr/bin/env python3
"""Apply a secret-free Provider Plan to a Development Sandbox home.

The Factory Backend builds the plan from the Provider Registry. This module is the one
interpreter that turns it into the files T3 Code and the agent CLIs read: provider
instances, Antigravity ACP credentials derived from ``ANTIGRAVITY_TOKENS``, and the
OpenCode environment file. It runs as root on Modal and as the unprivileged sandbox user
on OpenShell, so every path is relative to ``--home``/``HOME`` and no path outside it is
written.

The plan never contains a credential value. Credentials arrive in the environment, which
the launcher delivers; this module copies only the values T3's provider drivers need.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from typing import Any


def _secure_write(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.chmod(mode)
    temporary.replace(path)


def _json(value: Any) -> str:
    return json.dumps(value, indent=2) + "\n"


def _safe_relative(path: str) -> Path:
    """Reject absolute paths and traversal: a plan may only write under the sandbox home."""
    clean = Path(path)
    if clean.is_absolute() or ".." in clean.parts or not clean.parts:
        raise ValueError(f"Provider Plan path must stay under the sandbox home: {path!r}")
    return clean


def _read_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, OSError):
        return fallback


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
        settings["providerInstances"][instance_id] = {
            "driver": "antigravity",
            "displayName": display_name,
            "enabled": True,
        }
        models = [{
            "slug": "gemini-4-hydrogen",
            "name": "Gemini 4 Hydrogen",
            "isCustom": False,
            "isDefault": True,
            "aliases": [f"{instance_id}-default", "gemini-4-hydrogen-xhigh"],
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


def _write_opencode(plan: dict[str, Any], settings: dict[str, Any], env: dict[str, str], home: Path) -> None:
    entry = (plan.get("providers") or {}).get("opencode") or {}
    key = env.get("OPENCODE_GO_API_KEY", "").strip()
    env_path = Path(str(plan.get("opencode_env") or home / ".config" / "opencode" / "opencode.env"))
    values = {name: env[name].strip() for name in ("OPENCODE_GO_API_KEY", "EXA_API_KEY", "CONTEXT7_API_KEY") if env.get(name, "").strip()}
    if values:
        _secure_write(env_path, "".join(f"{name}={value}\n" for name, value in values.items()))
    else:
        env_path.unlink(missing_ok=True)
    enabled = key and bool(entry.get("enabled", True))
    if enabled:
        instance = {
            "driver": "opencode",
            "enabled": True,
            "binaryPath": str(entry.get("binary") or home / ".opencode" / "bin" / "opencode"),
        }
        current = settings["providerInstances"].get("opencode")
        if isinstance(current, dict):
            current.update(instance)
        else:
            settings["providerInstances"]["opencode"] = instance
    else:
        current = settings["providerInstances"].get("opencode")
        if isinstance(current, dict):
            current["enabled"] = False


def _write_existing_runtime(settings: dict[str, Any], plan: dict[str, Any], env: dict[str, str], home: Path) -> None:
    providers = plan.get("providers") or {}
    for provider, driver, env_flag, home_env in (
        ("claude", "claudeAgent", "CLAUDE_RUNTIME_INSTALLED", "CLAUDE_CONFIG_DIR"),
        ("codex", "codex", "CODEX_RUNTIME_INSTALLED", "CODEX_HOME"),
    ):
        entry = providers.get(provider) or {}
        configured_home = str(entry.get("home") or env.get(home_env) or "")
        enabled = bool(entry.get("enabled", True)) and bool(env.get(env_flag))
        instance: dict[str, Any] = {"driver": driver, "enabled": enabled}
        if configured_home:
            # T3 and the shared Writing Model both read the attached credential home here.
            instance["homePath"] = configured_home
        profile = env.get(f"{provider.upper()}_PROFILE")
        setup = entry.get("setup") or ("existing" if profile else "managed")
        if setup in {"existing", "managed"}:
            instance["config"] = {"setupMode": setup}
        if driver in {"claudeAgent", "codex"}:
            instance["usageAccess"] = "allowed"
        current = settings["providerInstances"].get(driver)
        if isinstance(current, dict):
            current.update(instance)
        else:
            settings["providerInstances"][driver] = instance


def _write_files(plan: dict[str, Any], home: Path) -> None:
    files = plan.get("files") or {}
    if not isinstance(files, dict):
        raise ValueError("Provider Plan files must be a mapping")
    for name, encoded in files.items():
        relative = _safe_relative(str(name))
        try:
            text = base64.b64decode(str(encoded), validate=True).decode("utf-8")
        except Exception as exc:  # noqa: BLE001 - a malformed plan is a launch error
            raise ValueError(f"Provider Plan file {name!r} is not base64 text") from exc
        _secure_write(home / relative, text, mode=0o644)


def _apply_defaults(settings: dict[str, Any], plan: dict[str, Any]) -> None:
    defaults = plan.get("t3_defaults")
    if not isinstance(defaults, dict) and plan.get("t3_defaults_path"):
        defaults = _read_json(Path(str(plan["t3_defaults_path"])), {})
    if not isinstance(defaults, dict):
        return
    defaults = dict(defaults)
    entry = defaults.pop("writingModelEntry", None)
    for key, value in defaults.items():
        if not settings.get(key):
            settings[key] = value
    if entry:
        try:
            try:
                from shared import writing_model
            except ImportError:  # installed beside this script in the image
                import writing_model
            writing_model.apply(settings, entry, os.environ)
        except Exception:  # noqa: BLE001 - a missing Writing Model must not stop the sandbox
            pass


def apply_plan(plan: dict[str, Any], *, env: dict[str, str] | None = None, home: Path | None = None) -> dict[str, Any]:
    """Apply one Provider Plan and return the settings written to ``t3_base``."""
    values = dict(os.environ if env is None else env)
    base = Path(str(plan.get("home") or home or values.get("HOME") or "/root")).expanduser()
    t3_base = Path(str(plan.get("t3_base") or values.get("T3_BASE_DIR") or base / ".t3")).expanduser()
    settings_path = t3_base / "userdata" / "settings.json"
    settings = _read_json(settings_path, {})
    if not isinstance(settings, dict):
        settings = {}
    instances = settings.get("providerInstances")
    if not isinstance(instances, dict):
        settings["providerInstances"] = {}
    _write_antigravity(plan, settings, values, base, t3_base)
    _write_opencode(plan, settings, values, base)
    _write_existing_runtime(settings, plan, values, base)
    _apply_defaults(settings, plan)
    _write_files(plan, base)
    _secure_write(settings_path, _json(settings), mode=0o644)
    return settings


def _plan_from_args(args: argparse.Namespace) -> dict[str, Any]:
    if args.plan:
        return json.loads(Path(args.plan).read_text(encoding="utf-8"))
    encoded = os.environ.get("FACTORY_PROVIDER_PLAN_B64", "").strip()
    if encoded:
        return json.loads(base64.b64decode(encoded))
    return {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, default=None, help="Plan JSON file. Defaults to FACTORY_PROVIDER_PLAN_B64.")
    parser.add_argument("--home", type=Path, default=None, help="Sandbox home. Defaults to HOME.")
    args = parser.parse_args(argv)
    try:
        plan = _plan_from_args(args)
        if args.home is not None:
            plan["home"] = str(args.home)
        apply_plan(plan)
    except Exception as exc:  # noqa: BLE001 - startup reports the reason and exits
        print(f"factory: provider setup failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
