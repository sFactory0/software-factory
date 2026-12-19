"""The LoginFlow protocol and the lazy registry of each Provider's login procedure.

Provider packages export ``FLOW``; importing them here stays lazy so this package never loads a login
procedure it does not need. A flow drives its attempt through the service (``begin_login``, ``update_login``,
``publish_login``, ``fail_login``); it never writes a credential itself.
"""

from __future__ import annotations

import importlib
from typing import Any, Protocol

FLOW_MODULES = {
    "codex": "sandbox.codex_login",
    "claude": "sandbox.claude_login",
    "antigravity": "sandbox.antigravity",
    "opencode": "sandbox.opencode",
}


class LoginFlow(Protocol):
    provider: str

    def begin(self, signs: Any, sign_in: dict) -> dict:
        """Start an attempt (a background worker is fine) and return its public view."""

    def poll(self, signs: Any, sign_in: dict) -> dict | None:
        """The public view of the current attempt."""

    def submit_code(self, signs: Any, sign_in: dict, code: str) -> dict:
        """Accept a pasted code or callback URL; raise ValueError when the Provider takes none."""

    def cancel(self, signs: Any, sign_in: dict) -> dict | None:
        """Cancel the live attempt and return its public view."""

    def check(self, signs: Any, sign_in: dict) -> dict:
        """Verify the saved credential, optionally, and record the result."""


def flow_for(provider: str) -> LoginFlow:
    module_name = FLOW_MODULES.get(provider)
    if module_name is None:
        raise ValueError("Unsupported Provider")
    flow = getattr(importlib.import_module(module_name), "FLOW", None)
    if flow is None:
        raise ValueError(f"{provider} has no sign-in login flow")
    return flow
