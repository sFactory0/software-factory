"""Run the configured Writing Model for backend consumers (Scratchpad Issues)."""

from __future__ import annotations

import json
import re

from sandbox.agent_config._core import resolve_writing_entry
from sandbox.quotas._models import QuotaError

from ._errors import INVALID_DRAFT, WritingModelUnavailable
from ._leases import CONSUMER_KIND, CONSUMER_LABEL, writing_call
from ._opencode import run_opencode

MAX_PROMPT_CHARS = 32_000
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE)
_EFFORT_KEYS = ("reasoningEffort", "effort", "thought_level", "variant")


def _effort(entry: dict) -> str:
    return (
        entry.get("effort")
        or next((o["value"] for o in entry.get("options") or [] if o.get("id") in _EFFORT_KEYS), None)
        or entry.get("default_effort")
        or "low"
    )


def _antigravity(entry: dict, prompt: str, store) -> str:
    from sandbox.quotas import _antigravity as agy

    with writing_call(store, "antigravity", agy.open_lease) as profile:
        return profile.generate(prompt, entry.get("model") or agy.MODEL, _effort(entry))


def _codex(entry: dict, prompt: str, store) -> str:
    from sandbox.quotas import _codex

    with writing_call(store, "codex", _codex.open_lease) as profile:
        return profile.generate(prompt, entry["model"], _effort(entry))


def _claude(entry: dict, prompt: str, store) -> str:
    from sandbox.quotas import _claude

    with writing_call(store, "claude", _claude.open_lease) as profile:
        return profile.generate(prompt, entry["model"], _effort(entry))


def _opencode(entry: dict, prompt: str, store) -> str:
    from sandbox.opencode import SignInUnavailable, shared_key
    from sandbox.sign_ins import SignIns

    if not entry["model"].startswith("opencode-go/"):
        return run_opencode(entry["model"], prompt, api_key=None, effort=_effort(entry))
    try:
        with shared_key(SignIns(store.database), consumer_label=CONSUMER_LABEL,
                        consumer_kind=CONSUMER_KIND) as api_key:
            return run_opencode(entry["model"], prompt, api_key=api_key, effort=_effort(entry))
    except SignInUnavailable:
        raise WritingModelUnavailable(
            "OpenCode Go sign-in is required for this Writing Model. Your draft is saved; "
            "open the OpenCode Sign-in in Settings → Providers, or choose another Writing Model."
        ) from None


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
            raise ValueError(INVALID_DRAFT) from None
        try:
            payload = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError:
            raise ValueError(INVALID_DRAFT) from None
    if not isinstance(payload, dict):
        raise ValueError(INVALID_DRAFT)
    return payload


def run_writing_json(prompt: str, *, store) -> tuple[dict, str]:
    """One structured completion on the Writing Model, with no fallback to another model."""
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError(f"Draft, answers, templates and the Issue Improvement Prompt exceed the {MAX_PROMPT_CHARS}-character AI input limit.")
    document = store.get_agent_config()[0]
    entry = resolve_writing_entry(document)
    if entry is None:
        raise WritingModelUnavailable("The selected Writing Model is not present in the Orchestration Spec catalog.")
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
