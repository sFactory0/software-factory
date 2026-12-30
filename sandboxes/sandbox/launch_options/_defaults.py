"""Launch Options that a fresh Admin Sandbox launch gets by default.

These are not command-line defaults: the CLI still requires ``--modal`` and ``--sops``, and an
explicit request field wins. The Factory Backend applies them only when a fresh-launch request
leaves the field unset and the launch is an Admin Sandbox (ADR 0161, amended 2026-12-30).
"""

from __future__ import annotations

ADMIN_TOOLING: tuple[str, ...] = ("modal", "sops")


def admin_tooling_defaults(admin: bool) -> dict[str, bool]:
    """The tooling options a fresh Admin Sandbox launch gets when the request leaves them unset."""
    enabled = bool(admin)
    return {name: enabled for name in ADMIN_TOOLING}
