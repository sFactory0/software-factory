"""Declared Factory Reservation scopes, their conflicts, and the factory a state database belongs to (ADR 0188).

The Live Factory and the Staging Factory are isolated stacks on one Factory Host, so their reservations may coexist.
The Factory Host reservation is exclusive: it conflicts with both factories because host maintenance can disrupt either.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

# The stack data directories are declared here as plain strings so this module stays stdlib-only when sent to a
# Factory Host interpreter (ADR 0247); sandbox.factory_instance imports the same constants.
PRODUCTION_DATA_DIR = "/opt/sandbox-dashboard/.data"
PRODUCTION_CUTOVER_DATA_DIR = "/opt/factory-production/.data"
PREVIEW_DATA_DIR = "/opt/factory-preview/.data"

# The Production Factory's factory.db, before and after its cutover (issue #765).
LIVE_STATE_DBS = frozenset({Path(PRODUCTION_DATA_DIR) / "factory.db", Path(PRODUCTION_CUTOVER_DATA_DIR) / "factory.db"})
# The Preview Factory's data directory, and its install directory, which holds a pre-move copy of its data.
STAGING_STATE_ROOTS = (Path(PREVIEW_DATA_DIR), Path("/opt/factory-staging"))


@dataclass(frozen=True)
class ScopeSpec:
    name: str
    label: str
    conflicts: frozenset[str]


SCOPES: dict[str, ScopeSpec] = {
    "live": ScopeSpec("live", "Live Factory", frozenset({"live", "host"})),
    "staging": ScopeSpec("staging", "Staging Factory", frozenset({"staging", "host"})),
    "host": ScopeSpec("host", "Factory Host", frozenset({"live", "staging", "host"})),
}

def checked_scope(name: str) -> str:
    if name not in SCOPES:
        raise ValueError(f"Unknown reservation scope {name!r}; choose from {', '.join(sorted(SCOPES))}.")
    return name


def covers(held: str, needed: str) -> bool:
    """A Factory Host reservation covers work on either factory; otherwise the scopes must match exactly."""
    return held == needed or held == "host"


def scope_for_factory_db(path: str | os.PathLike[str]) -> str | None:
    """The factory a Factory Host state database belongs to, or None for a Local Factory or any other path."""
    normalized = Path(os.path.normpath(os.fspath(path)))
    if normalized in LIVE_STATE_DBS:
        return "live"
    if any(root in normalized.parents for root in STAGING_STATE_ROOTS):
        return "staging"
    return None
