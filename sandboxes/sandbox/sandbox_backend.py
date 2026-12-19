"""Which Sandbox Backend owns a sandbox ID, read from its recorded Sandbox Features (ADR 0189, ADR 0210).

Every launch records its Sandbox Features with the backend, so routes that once assumed Modal dispatch on that
record. A sandbox with no record falls back to its ID prefix, the same rule the termination route applies.
"""

from __future__ import annotations

BACKENDS = ("modal", "openshell", "docker")
_PREFIXES = (("docker-", "docker"), ("openshell-", "openshell"))


def sandbox_backend(store, sandbox_id: str) -> str:
    """The backend that launched ``sandbox_id``: its Sandbox Features record first, then its ID prefix, then Modal."""
    recorded = getattr(store.get_sandbox_features(sandbox_id), "backend", None)
    if recorded in BACKENDS:
        return recorded
    for prefix, backend in _PREFIXES:
        if sandbox_id.startswith(prefix):
            return backend
    return "modal"
