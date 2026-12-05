"""Compile an effective Orchestration Spec into the files existing consumers read."""
from __future__ import annotations

import json
from typing import Any

from sandbox.providers._registry import get as get_provider

CODEX_PATH = "/etc/codex/config.toml"
CLAUDE_PATH = "/etc/claude-code/CLAUDE.md"
CLAUDE_SETTINGS_PATH = "/etc/claude-code/managed-settings.json"
T3_DEFAULTS_PATH = "/run/factory/t3-defaults.json"
OPENCODE_PATH = "/root/.config/opencode/opencode.json"


def _driver(provider: str) -> str:
    automation = get_provider(provider).automation
    if automation is None:
        raise ValueError(f"Provider {provider!r} has no T3 automation driver")
    return automation.driver


def _target(entry: dict[str, Any]) -> dict[str, Any]:
    target = {"providerInstanceId": _driver(entry["provider"]), "model": entry["model"]}
    if entry["provider"] == "codex":
        target["options"] = {"reasoningEffort": entry["effort"]}
    return target


def _delegation_sentence(spec: dict[str, Any]) -> str:
    roles = spec["subagents"]["roles"]
    primary = roles["default"]["delegate"]
    lookup_effort = roles.get("lookup", {}).get("delegate", {}).get("effort", "medium")
    fallback = roles["default"].get("fallback", [])
    alternative = _target(fallback[0]) if fallback else None
    if alternative and alternative["providerInstanceId"] == "claudeAgent":
        alternative.pop("options", None)
    parts = [
        "Factory delegation default: when you call the T3 `delegate_task` tool and the user has not named a model or provider for the child, always pass `target` explicitly instead of inheriting your own model: ",
        json.dumps(_target(primary), separators=(",", ":")),
        f', or "{lookup_effort}" for read-only lookups.',
    ]
    if alternative:
        parts.append(
            f" If `{_driver(primary['provider'])}` lists no `{primary['model']}` in `orchestrator_capabilities`, use "
            f"`{json.dumps(alternative, separators=(',', ':'))}` and say so."
        )
    parts.append(" If the user names a model or provider, use theirs. With neither available, stop and report to the operator (an unattended run reports `Needs decision`). Never omit `target` for delegated work.")
    return "".join(parts)


def compile_codex(spec: dict[str, Any]) -> str:
    role = spec["subagents"]["roles"]["default"]
    delegate = role["delegate"]
    # A Codex subagent cannot leave Codex, so [agents] takes the role's native Codex model, or the
    # delegate target when that is itself a Codex one. A delegate on another provider sets neither.
    on_codex = delegate["provider"] == "codex"
    model = (role.get("native") or {}).get("codex") or (delegate["model"] if on_codex else None)
    agents = ""
    if model:
        agents += f"default_subagent_model = {json.dumps(model)}\n"
        if on_codex:
            agents += f"default_subagent_reasoning_effort = {json.dumps(delegate['effort'])}\n"
    instruction = _delegation_sentence(spec)
    return (
        "# Factory-managed sandbox defaults. User, project, and explicit spawn settings can override these.\n"
        "# `delegate_task` inherits the caller's model unless `target` is passed, so the instruction asks for it.\n"
        "developer_instructions = '''\n" + instruction + "\n'''\n" + ("\n[agents]\n" + agents if agents else "")
    )


def compile_claude(spec: dict[str, Any]) -> str:
    instruction = _delegation_sentence(spec).removeprefix("Factory delegation default: ")
    instruction = instruction[0].upper() + instruction[1:]
    entry = spec["subagents"]["roles"]["default"]["delegate"]
    rendered = json.dumps(_target(entry), separators=(",", ":"))
    instruction = instruction.replace(rendered, f"`{rendered}`", 1)
    return "# Factory delegation default\n\n" + instruction + "\n"


def compile_t3_defaults(spec: dict[str, Any]) -> dict[str, Any]:
    """What T3's startup fills into settings.json: the thread mode, Favorites, and the selected Writing Model."""
    defaults: dict[str, Any] = {"defaultThreadEnvMode": spec["t3"]["default_thread_env_mode"]}
    favorites = [
        {"provider": entry["provider"], "model": entry["model"]}
        for entry in spec["t3"].get("favorites", [])
    ]
    if favorites:
        defaults["favorites"] = favorites
    selected = spec["writing_model"]["selected"]
    entry = next((row for row in spec["models"]["writing"] if row["id"] == selected), None)
    if entry is not None:
        defaults["writingModelEntry"] = entry
    return defaults


def compile_opencode(spec: dict[str, Any]) -> str:
    def unwrap(value: Any, path: tuple[str, ...] = ()) -> Any:
        if isinstance(value, dict):
            return {key: unwrap(child, (*path, key)) for key, child in value.items()}
        if isinstance(value, list):
            # OpenCode lists the variable names a provider needs under provider.<id>.env; the spec
            # holds them as {env:NAME} references, so every provider's list is unwrapped, not one id.
            if len(path) == 3 and path[0] == "provider" and path[2] == "env":
                return [child[5:-1] if isinstance(child, str) and child.startswith("{env:") and child.endswith("}") else child
                        for child in value]
            return [unwrap(child, path) for child in value]
        return value

    return json.dumps(unwrap(spec["opencode"]["settings"]), indent=2, ensure_ascii=False) + "\n"


def compile_claude_subagent_model(spec: dict[str, Any]) -> str | None:
    model = spec["subagents"]["force_subagent_model"]
    return None if model == "off" else model


def compile_files(spec: dict[str, Any]) -> dict[str, str]:
    model = compile_claude_subagent_model(spec)
    files = {
        CODEX_PATH: compile_codex(spec),
        CLAUDE_PATH: compile_claude(spec),
        T3_DEFAULTS_PATH: json.dumps(compile_t3_defaults(spec), separators=(",", ":")),
        OPENCODE_PATH: compile_opencode(spec),
    }
    files[CLAUDE_SETTINGS_PATH] = json.dumps(
        {"env": {"CLAUDE_CODE_SUBAGENT_MODEL": model} if model is not None else {}}, separators=(",", ":")
    )
    return files


def resolve_effective_spec(config: dict[str, str] | None = None) -> tuple[dict[str, Any], str | None]:
    """Read the host's effective document, or use the repository Built-in Default locally."""
    import os

    from ._core import load_default

    values = {**os.environ, **(config or {})}
    if values.get("FACTORY_BACKEND_LOCAL") == "1":
        from sandbox.apps._store import get_default_store

        return get_default_store().get_agent_config()[0], None
    import modal

    try:
        local = modal.is_local()
    except AssertionError:
        local = True
    if not local:
        from sandbox.apps._store import get_default_store

        return get_default_store().get_agent_config()[0], None
    try:
        endpoint = values.get("MODAL_SANDBOX_ENDPOINT_URL", "").rstrip("/")
        user, password = values.get("WEB_UI_USERNAME"), values.get("WEB_UI_PASSWORD")
        if not endpoint or not user or not password:
            raise RuntimeError("Factory Backend credentials are not configured")
        import httpx
        import yaml

        response = httpx.get(endpoint + "/api/agent-config", auth=(user, password), timeout=15)
        response.raise_for_status()
        from ._core import parse_yaml, validate_document

        return validate_document(parse_yaml(response.json()["yaml"])), None
    except Exception as exc:
        return load_default(), f"Factory Backend Orchestration Spec unavailable ({type(exc).__name__}); using the Built-in Default"
