"""Instance ids and homes for the accounts one launch selects (ADR 0214, amendment 2026-12-16).

The primary Selected Account (index 0) keeps the Provider's default T3 provider instance and default home, so the
terminal CLI, the Writing Model and T3's default instance all use it. Every other selected account is named from its
account, and its home is the default home with a number: ``/root/.codex-profile-2``, then ``-3`` and so on.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

# The T3 provider instance that each Provider's primary Selected Account uses.
DEFAULT_INSTANCE_ID = {"antigravity": "antigravity", "codex": "codex", "claude": "claudeAgent", "opencode": "opencode"}
_WORD = re.compile(r"[a-z0-9]+")


def slug(name: str) -> str:
    """Lowercase a-z0-9 runs joined by hyphens. A name with none of them is ``account``."""
    return "-".join(_WORD.findall(name.lower())) or "account"


def instance_ids(provider: str, account_names: Sequence[str]) -> list[str]:
    """One instance id per account, primary first.

    The primary takes the default id. Each other account takes ``<default>-<slug of its name>``, with ``-2``, ``-3``
    and so on added when that id is already taken by an earlier account.
    """
    default = DEFAULT_INSTANCE_ID[provider]
    taken: set[str] = set()
    result: list[str] = []
    for index, name in enumerate(account_names):
        candidate = default
        if index > 0:
            base = f"{default}-{slug(name)}"
            candidate, suffix = base, 2
            while candidate in taken:
                candidate = f"{base}-{suffix}"
                suffix += 1
        taken.add(candidate)
        result.append(candidate)
    return result


def account_home(default_home: str, index: int) -> str:
    """The home of the account at ``index``: the default home for the primary, then ``-2``, ``-3`` and so on."""
    if index < 0:
        raise ValueError("An account index cannot be negative")
    return default_home if index == 0 else f"{default_home}-{index + 1}"
