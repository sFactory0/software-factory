"""Provider-gated Writing Model options, reusing the Builder's ``ModelChoice`` shape.

A Provider is offered when one of its Sign-ins is eligible now (ADR 0204). Antigravity is always offered, as before, and
its readiness says whether a Sign-in can be leased. ``env`` is accepted for the existing callers and is not consulted:
the environment is no longer a Sign-in source.
"""

from __future__ import annotations

from typing import Mapping

from sandbox.apps._models import ModelChoice, ModelOption
from sandbox.sign_ins import SignIns

from ._leases import STORE_PROVIDER, TITLES, reason_of, unavailable_text

_EFFORT_LABELS = {
    "low": "Low",
    "medium": "Medium",
    "high": "High",
    "xhigh": "Extra High",
    "max": "Max",
    "ultrathink": "Ultrathink",
}


class WritingModelOption(ModelChoice):
    """A selectable Writing Model plus whether Scratchpad Issues can run it right now."""

    id: str
    issues_ready: bool = True
    issues_detail: str = ""


def _rows(store, provider: str) -> list[dict]:
    """The Provider's Sign-ins with their eligibility, in the store's automatic order."""
    return SignIns(store.database).eligibility(STORE_PROVIDER[provider])


def _offered(provider: str, store) -> bool:
    if provider == "antigravity":
        return True
    return any(row["eligible"] for row in _rows(store, provider))


def _readiness(entry: dict, store, offered: bool) -> tuple[bool, str]:
    provider = entry["provider"]
    if provider == "opencode" and not str(entry["model"]).startswith("opencode-go/"):
        if offered:
            return True, "Free OpenCode models need no credentials"
        return False, "Not configured on this Factory Backend"
    rows = _rows(store, provider)
    store_id = STORE_PROVIDER[provider]
    if any(row["eligible"] for row in rows):
        return True, f"{TITLES[store_id]} sign-in is ready"
    text = unavailable_text(store_id, reason_of(rows))
    return False, text[:1].upper() + text[1:]


def writing_model_options(env: Mapping[str, str], store, selected: str | None = None) -> list[WritingModelOption]:
    options = []
    document, _ = store.get_agent_config()
    selected = selected or document["writing_model"]["selected"]
    entries = document["models"]["writing"]
    for entry in entries:
        entry_id = entry["id"]
        offered = _offered(entry["provider"], store)
        if not offered and entry_id != selected:
            continue
        ready, detail = _readiness(entry, store, offered)
        thought_levels = [
            ModelOption(id=effort, label=_EFFORT_LABELS.get(effort, effort.title()))
            for effort in entry.get("efforts") or []
        ]
        options.append(WritingModelOption(
            id=entry_id, provider=entry["provider"], model=entry["model"], label=entry["label"],
            is_default=entry_id == document["writing_model"]["selected"],
            thought_levels=thought_levels,
            default_thought_level=entry.get("default_effort"),
            issues_ready=ready, issues_detail=detail,
        ))
    return options
