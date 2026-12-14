"""Compile an effective Orchestration Spec into the files existing consumers read."""
from __future__ import annotations

import json
from typing import Any

from sandbox.providers._registry import get as get_provider
from sandbox.workstation._context import WorkstationContext
from sandbox.workstation._inject import context_files, context_markdown, opencode_settings

from ._core import resolve_writing_entry

CODEX_PATH = "/etc/codex/config.toml"
CLAUDE_PATH = "/etc/claude-code/CLAUDE.md"
CLAUDE_SETTINGS_PATH = "/etc/claude-code/managed-settings.json"
T3_DEFAULTS_PATH = "/run/factory/t3-defaults.json"
OPENCODE_PATH = "/root/.config/opencode/opencode.json"


def _value(entry: Any, name: str, default: Any = None) -> Any:
    return entry.get(name, default) if isinstance(entry, dict) else getattr(entry, name, default)


def _driver(provider: str) -> str:
    row = get_provider(provider)
    if row.automation is not None:
        return row.automation.driver
    if row.id == "opencode":
        return "opencode"
    raise ValueError(f"Provider {provider!r} has no T3 driver")


def _run_target(selection: Any, instance_id: str | None = None) -> dict[str, Any]:
    """The exact T3 `delegate_task` target for one run-scoped selection."""
    target: dict[str, Any] = {
        "providerInstanceId": instance_id or _driver(_value(selection, "provider")),
        "model": _value(selection, "model"),
    }
    options = _value(selection, "options", {}) or {}
    if options:
        target["options"] = dict(options)
    return target


def _run_delegation_sentence(selection: Any, instance_id: str | None = None) -> str:
    target = json.dumps(_run_target(selection, instance_id), separators=(",", ":"))
    return (
        "Run delegation policy: this run selected a Subagent Model. For every T3 "
        "`delegate_task` child, including discovery, review, and verification tasks, always "
        f"pass `target` explicitly: {target}. Do not use provider-native subagents. Do not "
        "substitute another model or a fallback. If `orchestrator_capabilities` does not list "
        "this target, stop and report to the operator (an unattended run reports `Needs "
        "decision`). Never omit `target` for delegated work."
    )


def _run_codex_agents(selection: Any) -> str:
    if _value(selection, "provider") != "codex":
        return ""
    agents = f"default_subagent_model = {json.dumps(_value(selection, 'model'))}\n"
    options = _value(selection, "options", {}) or {}
    effort = options.get("reasoningEffort") or options.get("effort")
    if effort:
        agents += f"default_subagent_reasoning_effort = {json.dumps(effort)}\n"
    return agents


def compile_codex(
    spec: dict[str, Any],
    *,
    run_selection: Any = None,
    run_instance_id: str | None = None,
    workstation: WorkstationContext | None = None,
) -> str:
    context = context_markdown(workstation) if workstation is not None else ""
    if run_selection is not None:
        instruction = _run_delegation_sentence(run_selection, run_instance_id)
        if context:
            instruction += "\n" + context
        agents = _run_codex_agents(run_selection)
        return (
            "# Factory-managed sandbox defaults. User, project, and explicit spawn settings can override these.\n"
            "# This run selected one Subagent Model; delegate only through T3 `delegate_task`.\n"
            "developer_instructions = \'\'\'\n" + instruction + "\n\'\'\'\n" + ("\n[agents]\n" + agents if agents else "")
        )
    if context:
        return (
            "# Factory-managed sandbox defaults. User, project, and explicit spawn settings can override these.\n"
            "# No factory-wide Subagent Model default: `delegate_task` inherits the caller's model unless `target` is passed.\n"
            "developer_instructions = \'\'\'\n" + context + "\'\'\'\n"
        )
    return (
        "# Factory-managed sandbox defaults. User, project, and explicit spawn settings can override these.\n"
        "# No factory-wide Subagent Model default: `delegate_task` inherits the caller's model unless `target` is passed.\n"
    )


def compile_claude(
    spec: dict[str, Any],
    *,
    run_selection: Any = None,
    run_instance_id: str | None = None,
    workstation: WorkstationContext | None = None,
) -> str:
    context = context_markdown(workstation) if workstation is not None else ""
    if run_selection is not None:
        return (
            "# Factory run delegation policy\n\n"
            + _run_delegation_sentence(run_selection, run_instance_id)
            + "\n"
            + (context if context else "")
        )
    return (
        "# Factory delegation policy\n\n"
        "No factory-wide Subagent Model default is configured. When you call the T3 `delegate_task` tool "
        "without a `target`, the child inherits your model. If the user names a model or provider, use theirs.\n"
        + (context if context else "")
    )


def compile_t3_defaults(spec: dict[str, Any]) -> dict[str, Any]:
    """What T3's startup fills into settings.json: the thread mode, auto-settle, Favorites, and the Writing Model."""
    defaults: dict[str, Any] = {"defaultThreadEnvMode": spec["t3"]["default_thread_env_mode"]}
    auto_settle = spec["t3"].get("auto_settle")
    if auto_settle is not None:
        defaults["sidebarAutoSettleAfterDays"] = auto_settle["inactive_days"]
        defaults["sidebarAutoSettleOnMerge"] = auto_settle["on_merge"]
        defaults["sidebarAutoSettleKeepPullRequests"] = auto_settle["keep_pull_requests"]
    favorites = [
        {"provider": entry["provider"], "model": entry["model"]}
        for entry in spec["t3"].get("favorites", [])
    ]
    if favorites:
        defaults["favorites"] = favorites
    entry = resolve_writing_entry(spec)
    if entry is not None:
        defaults["writingModelEntry"] = entry
    return defaults


def compile_opencode(
    spec: dict[str, Any], *, workstation: WorkstationContext | None = None
) -> str:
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

    settings = spec["opencode"]["settings"]
    if workstation is not None:
        settings = opencode_settings(settings, workstation)
    return json.dumps(unwrap(settings), indent=2, ensure_ascii=False) + "\n"


def install_modal_context(
    env: dict[str, str],
    spec: dict[str, Any],
    *,
    request: Any,
    sandbox_name: str,
    repository: str | None,
    has_github: bool,
    effects_env: dict[str, str],
    has_t3: bool,
    has_factory_host: bool = False,
) -> dict[str, str]:
    """Set a Modal sandbox's Workstation Context and compile the files its agents read."""
    from shared.image._manifest import manifest_digest

    vm = bool(getattr(request, "vm", False))
    from_snapshot = bool(getattr(request, "from_snapshot", None))
    capabilities = {"browser"}
    if has_t3 and effects_env.get("ENABLE_T3") == "1":
        capabilities.add("t3")
    if not getattr(request, "no_cloudflare", False):
        capabilities.add("cloudflare")
    for name, enabled in (
        ("docker", vm), ("modal", bool(getattr(request, "modal", False))),
        ("react-native", bool(getattr(request, "react_native", False))),
        ("sops", bool(getattr(request, "sops", False))), ("xfce", bool(getattr(request, "xfce", False))),
    ):
        if enabled:
            capabilities.add(name)
    context = WorkstationContext(
        kind="modal-vm-sandbox" if vm else "modal-sandbox",
        backend="modal",
        isolation="vm" if vm else "gvisor",
        sandbox_id=sandbox_name,
        repository=repository,
        manifest_version=None if from_snapshot else 1,
        manifest_digest=None if from_snapshot else manifest_digest(),
        capabilities=tuple(sorted(capabilities)),
        access={
            "factory_host": "available" if has_factory_host else "none",
            "github": "available" if has_github else "unavailable",
        },
        unknown=("image manifest (snapshot)",) if from_snapshot else (),
    )
    env.update(context.environment())
    env["WORKSTATION_CONTEXT_FILE"] = "/etc/factory/workstation.json"
    env["WORKSTATION_CONTEXT_MARKDOWN"] = "/etc/factory/workstation.md"
    return compile_files(spec, workstation=context)


def compile_files(
    spec: dict[str, Any],
    *,
    run_selection: Any = None,
    run_instance_id: str | None = None,
    workstation: WorkstationContext | None = None,
) -> dict[str, str]:
    # A run-scoped Claude choice becomes the managed native default; another provider
    # leaves no forced Claude model behind and the instruction forbids native children.
    model = None
    if run_selection is not None and _value(run_selection, "provider") == "claude":
        model = _value(run_selection, "model")
    files = {
        CODEX_PATH: compile_codex(
            spec, run_selection=run_selection, run_instance_id=run_instance_id, workstation=workstation
        ),
        CLAUDE_PATH: compile_claude(
            spec, run_selection=run_selection, run_instance_id=run_instance_id, workstation=workstation
        ),
        T3_DEFAULTS_PATH: json.dumps(compile_t3_defaults(spec), separators=(",", ":")),
        OPENCODE_PATH: compile_opencode(spec, workstation=workstation),
    }
    if workstation is not None:
        files.update(context_files(workstation))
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
