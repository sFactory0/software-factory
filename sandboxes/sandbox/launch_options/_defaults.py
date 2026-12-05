"""Launch Options that a fresh launch of the factory repository gets by default.

These are not command-line defaults: the CLI still requires ``--modal`` and ``--sops``, and an
explicit request field wins. The Factory Backend applies them only when a fresh-launch request
leaves the field unset (ADR 0161).
"""

from __future__ import annotations

from sandbox.provenance import FACTORY_REPOSITORY_NAME

FACTORY_REPOSITORY_TOOLING: tuple[str, ...] = ("modal", "sops")


def factory_tooling_defaults(repository: str | None) -> dict[str, bool]:
    """The tooling options a fresh launch of ``repository`` gets when the request leaves them unset."""
    bare_name = (repository or "").strip().rstrip("/").rsplit("/", 1)[-1]
    enabled = bare_name.casefold() == FACTORY_REPOSITORY_NAME.casefold()
    return {name: enabled for name in FACTORY_REPOSITORY_TOOLING}
