"""Run the configured Writing Model for backend consumers (Scratchpad Issues)."""

from __future__ import annotations

import json
import os
import re

from sandbox.quotas._models import QuotaError

from ._errors import INVALID_DRAFT, WritingModelUnavailable
from ._opencode import run_opencode

MAX_PROMPT_CHARS = 32_000
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE)


def _effort(entry: dict) -> str:
    return next((o["value"] for o in entry["options"] or [] if o["id"] in ("reasoningEffort", "effort")), "low")


def _antigravity(entry: dict, prompt: str, store) -> str:
    from sandbox.quotas import _antigravity as agy

    accounts = agy.configured_profiles(store)
    accounts = [account for account in accounts if getattr(account[1], "signed_in", True)]
    if not accounts:
        raise QuotaError("Antigravity sign-in is required. Open Antigravity Profiles.")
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
    api_key = None
    if entry["model"].startswith("opencode-go/"):
        from sandbox.opencode import signing_key

        api_key = signing_key(os.environ, store)
        if not api_key:
            raise WritingModelUnavailable(
                "OpenCode Go sign-in is required for this Writing Model. Your draft is saved; "
                "open the OpenCode Sign-in on the Providers page, or choose another Writing Model."
            )
    return run_opencode(entry["model"], prompt, api_key=api_key)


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
    entry_id = document["writing_model"]["selected"]
    entry = next((item for item in document["models"]["writing"] if item["id"] == entry_id), None)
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
