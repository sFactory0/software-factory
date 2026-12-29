"""Provider-gated Writing Model options, reusing the ``ModelChoice`` shape.

A Provider is offered when one of its Sign-ins is eligible now (ADR 0204). Antigravity is always offered, as before, and
its readiness says whether a Sign-in can be leased. ``env`` is accepted for the existing callers and is not consulted:
the environment is no longer a Sign-in source.
"""

from __future__ import annotations

from typing import Mapping

from sandbox.apps._models import ModelChoice, ModelOption
from sandbox.providers import titles
from sandbox.sign_ins import SignIns

# The Writing Model's provider names, mapped to the Sign-in store's Provider ids.
STORE_PROVIDER = {"antigravity": "antigravity", "codex": "codex", "claudeAgent": "claude", "opencode": "opencode"}
TITLES = titles()
# The store's own order for an automatic lease: the most useful reason first.
_PRIORITY = ("all_in_use", "login_in_progress", "unknown_held", "not_ready", "removal_pending")
_MESSAGES = {
    "none_configured": "no {title} sign-in is configured; add one under Settings → Providers",
    "all_in_use": "every {title} sign-in is in use by another run; retry later",
    "login_in_progress": "a {title} sign-in is being signed in; retry when it finishes",
    "unknown_held": "a {title} sign-in is held after an unconfirmed stop; recover it under Settings → Providers",
    "not_ready": "no {title} sign-in is ready; sign in again under Settings → Providers",
    "removal_pending": "{title} sign-ins are being removed; add one under Settings → Providers",
}


def unavailable_text(provider: str, reason: str) -> str:
    """Why no Sign-in can serve a call, as a lower-case clause that follows "is unavailable:"."""
    return _MESSAGES.get(reason, _MESSAGES["not_ready"]).format(title=TITLES[provider])


def reason_of(rows: list[dict]) -> str:
    """The reason to report when eligibility allows nothing: the most useful one present, as the store orders them."""
    if not rows:
        return "none_configured"
    present = {row["reason"] for row in rows}
    return next((reason for reason in _PRIORITY if reason in present), "not_ready")


_EFFORT_LABELS = {
    "low": "Low",
    "medium": "Medium",
    "high": "High",
    "xhigh": "Extra High",
    "max": "Max",
    "ultrathink": "Ultrathink",
}


class WritingModelOption(ModelChoice):
    """A selectable Writing Model plus whether its Provider can run it right now."""

    id: str
    provider_ready: bool = True
    provider_detail: str = ""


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
            provider_ready=ready, provider_detail=detail,
        ))
    return options
