"""Run the configured Writing Model for backend consumers (Scratchpad Issues)."""

from __future__ import annotations

import json
import re

from sandbox.quotas._models import QuotaError
from shared.writing_model import ENTRIES

from ._errors import WritingModelUnavailable
from ._opencode import run_opencode

MAX_PROMPT_CHARS = 32_000
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE)
_ACCOUNT_PREFERENCE = ("anv", "mgh")


def _effort(entry: dict) -> str:
    return next((o["value"] for o in entry["options"] or [] if o["id"] in ("reasoningEffort", "effort")), "low")


def _antigravity(entry: dict, prompt: str, store) -> str:
    from sandbox.quotas import _antigravity as agy

    accounts = agy.configured_profiles()
    accounts.sort(key=lambda a: _ACCOUNT_PREFERENCE.index(a[0].lower()) if a[0].lower() in _ACCOUNT_PREFERENCE else 99)
    return agy.AntigravityProfile(accounts[0][1]).generate(prompt)


def _codex(entry: dict, prompt: str, store) -> str:
    from sandbox.quotas import _codex

    with _codex.open_profile(store) as profile:
        return profile.generate(prompt, entry["model"], _effort(entry))


def _claude(entry: dict, prompt: str, store) -> str:
    from sandbox.quotas import _claude

    with _claude.open_profile(store) as profile:
        return profile.generate(prompt, entry["model"], _effort(entry))


def _opencode(entry: dict, prompt: str, store) -> str:
    return run_opencode(entry["model"], prompt)


_ADAPTERS = {"antigravity": _antigravity, "codex": _codex, "claudeAgent": _claude, "opencode": _opencode}


def parse_json_object(text: str) -> dict:
    cleaned = (text or "").strip()
    fenced = _CODE_FENCE_RE.match(cleaned)
    if fenced:
        cleaned = fenced.group(1).strip()
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("The AI returned an invalid issue draft") from None
        try:
            payload = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError:
            raise ValueError("The AI returned an invalid issue draft") from None
    if not isinstance(payload, dict):
        raise ValueError("The AI returned an invalid issue draft")
    return payload


def run_writing_json(prompt: str, *, store) -> tuple[dict, str]:
    """One structured completion on the Writing Model, with no fallback to another model."""
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError(f"Draft, answers, and template exceed the {MAX_PROMPT_CHARS}-character AI input limit.")
    entry_id = store.get_factory_settings().writing_model
    entry = ENTRIES[entry_id]
    try:
        text = _ADAPTERS[entry["provider"]](entry, prompt, store)
    except WritingModelUnavailable:
        raise
    except QuotaError as exc:
        raise WritingModelUnavailable(
            f"The Writing Model ({entry['label']}) is unavailable: {exc}. Your draft is saved; retry Improve later."
        ) from None
    except Exception:
        raise WritingModelUnavailable(
            f"The Writing Model ({entry['label']}) is unavailable. Your draft is saved; retry Improve later."
        ) from None
    return parse_json_object(text), entry["label"]
