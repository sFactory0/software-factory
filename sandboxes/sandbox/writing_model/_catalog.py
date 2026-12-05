"""Provider-gated Writing Model options, reusing the Builder's ``ModelChoice`` shape."""

from __future__ import annotations

from typing import Mapping

from sandbox.apps._models import ModelChoice
from sandbox.quotas._models import QuotaError

# What makes each provider available on this Factory Backend. Codex and Claude follow their Sign-in Pool, which is on
# by default on a Factory Host. OpenCode is the exception: its saved OpenCode Sign-in decides, and the variable is the fallback.
_GATES = {
    "antigravity": None,
    "codex": "codex",
    "claudeAgent": "claude",
    "opencode": "OPENCODE_GO_API_KEY",
}


class WritingModelOption(ModelChoice):
    """A selectable Writing Model plus whether Scratchpad Issues can run it right now."""

    id: str
    issues_ready: bool = True
    issues_detail: str = ""


def _profile_b_readiness(store, provider: str) -> tuple[bool, str]:
    label = "Codex" if provider == "codex" else "Claude"
    try:
        rows = store.get_quota_state().profiles
    except Exception:
        return True, f"{label} profile B has not been checked yet"
    row = next((r for r in rows if (r.provider, r.profile) == ("codex" if provider == "codex" else "claude", "B")), None)
    if row is None:
        return True, f"{label} profile B has not been checked yet; run Check Quotas"
    if row.error:
        return False, f"{label} profile B: {row.error}"
    return True, f"{label} profile B is signed in"


def _readiness(entry: dict, store) -> tuple[bool, str]:
    provider = entry["provider"]
    if provider == "antigravity":
        from sandbox.quotas import _antigravity
        try:
            count = sum(bool(getattr(source, "signed_in", True)) for _, source in _antigravity.configured_profiles(store))
        except QuotaError:
            return False, "No usable Antigravity account; open Antigravity Profiles"
        return (True, f"{count} Antigravity account(s) configured") if count else (False, "Antigravity sign-in required; open Antigravity Profiles")
    if provider == "opencode":
        if str(entry["model"]).startswith("opencode-go/"):
            return True, "OpenCode Go sign-in is configured"
        return True, "Free OpenCode models need no credentials"
    return _profile_b_readiness(store, provider)


def _offered(provider: str, env: Mapping[str, str], store) -> bool:
    gate = _GATES[provider]
    if gate is None:
        return True
    if provider == "opencode":
        from sandbox.opencode import is_available
        return is_available(env, store)
    from sandbox.host_config import pool_prefix
    return bool(pool_prefix(gate, env))


def writing_model_options(env: Mapping[str, str], store, selected: str | None = None) -> list[WritingModelOption]:
    options = []
    document, _ = store.get_agent_config()
    selected = selected or document["writing_model"]["selected"]
    entries = document["models"]["writing"]
    for entry in entries:
        entry_id = entry["id"]
        offered = _offered(entry["provider"], env, store)
        if not offered and entry_id != selected:
            continue
        ready, detail = _readiness(entry, store) if offered else (False, "Not configured on this Factory Backend")
        options.append(WritingModelOption(
            id=entry_id, provider=entry["provider"], model=entry["model"], label=entry["label"],
            is_default=entry_id == document["writing_model"]["selected"], issues_ready=ready, issues_detail=detail,
        ))
    return options
