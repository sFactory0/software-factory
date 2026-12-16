"""Sandbox termination evidence and classification.

A stopped Development Sandbox keeps one record with enough metadata and evidence
to explain why the Factory observed it stop. A confirmed operator termination or
a lifetime expiry has a reason; anything else remains Unknown with the available
evidence (exit code, timing, source) rather than guessing.
"""

from ._models import (
    LIFETIME_TOLERANCE_SECS,
    SandboxTermination,
    TerminationReason,
    TerminationSource,
    classify_observed_termination,
    utc_now_iso,
)
from ._service import (
    listing_entry,
    reconcile_terminations,
    record_factory_termination,
    record_observed_termination,
)
from ._store import (
    TERMINATION_RETENTION,
    delete_termination,
    get_termination,
    list_terminations,
    prune_terminations,
    record_termination,
)

__all__ = [
    "LIFETIME_TOLERANCE_SECS",
    "SandboxTermination",
    "TERMINATION_RETENTION",
    "TerminationReason",
    "TerminationSource",
    "classify_observed_termination",
    "delete_termination",
    "get_termination",
    "list_terminations",
    "listing_entry",
    "prune_terminations",
    "reconcile_terminations",
    "record_factory_termination",
    "record_observed_termination",
    "record_termination",
    "utc_now_iso",
]
