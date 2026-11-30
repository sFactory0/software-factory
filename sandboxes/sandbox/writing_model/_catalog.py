"""Provider-gated Writing Model options, reusing the Builder's ``ModelChoice`` shape."""

from __future__ import annotations

from typing import Mapping

from sandbox.apps._models import ModelChoice
from sandbox.quotas._models import QuotaError
from shared.writing_model import DEFAULT_ENTRY, ENTRIES

# The environment variable that makes each provider available on this Factory Backend.
_GATES = {
    "antigravity": None,
    "codex": "CODEX_PROFILE_VOLUME_PREFIX",
    "claudeAgent": "CLAUDE_PROFILE_VOLUME_PREFIX",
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


def _readiness(provider: str, store) -> tuple[bool, str]:
    if provider == "antigravity":
        from sandbox.quotas import _antigravity
        try:
            count = len(_antigravity.configured_profiles())
        except QuotaError:
            return False, "No Antigravity accounts are configured in ANTIGRAVITY_TOKENS"
        return True, f"{count} Antigravity account(s) configured"
    if provider == "opencode":
        return True, "Free OpenCode models need no credentials"
    return _profile_b_readiness(store, provider)


def writing_model_options(env: Mapping[str, str], store, selected: str = DEFAULT_ENTRY) -> list[WritingModelOption]:
    options = []
    for entry_id, entry in ENTRIES.items():
        gate = _GATES[entry["provider"]]
        offered = gate is None or bool(env.get(gate))
        if not offered and entry_id != selected:
            continue
        ready, detail = _readiness(entry["provider"], store) if offered else (False, "Not configured on this Factory Backend")
        options.append(WritingModelOption(
            id=entry_id, provider=entry["provider"], model=entry["model"], label=entry["label"],
            is_default=entry_id == DEFAULT_ENTRY, issues_ready=ready, issues_detail=detail,
        ))
    return options
