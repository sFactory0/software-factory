"""Lease bookkeeping for consumers: reattach a sandbox's or a run's live leases, then hold or release them.

``sandbox.sign_ins`` owns every lease transition. This module chooses which transition a consumer takes after
its sandbox or run ends. A lease is held, never silently released, whenever its save or its stop is unconfirmed.

The store has no public lookup by consumer reference, so this module finds the consumer's lease tokens and
states and rebuilds each lease through ``SignIns.reattach``.
"""

from __future__ import annotations

import logging
from typing import Iterable

from sandbox.sign_ins import Lease, LeaseLost, SignIns

logger = logging.getLogger(__name__)

UNCONFIRMED = "The consumer could not confirm its save or its stop"

# A lease and its account's index in one sandbox: 0 is the Provider's primary account, 1 the next one, and so on.
# The index picks the account's own home, so save-back never reads one account's files from another's home.
AccountLease = tuple[int, Lease]

_LIVE_LEASES = (
    "SELECT token, state FROM sign_in_leases "
    "WHERE consumer_kind = ? AND external_ref = ? AND state IN ('active', 'held') ORDER BY created, rowid"
)


def live_leases(signs: SignIns, *, consumer_kind: str, external_ref: str) -> list[tuple[str, Lease]]:
    """The active and held leases one consumer recorded for one external reference, as ``(state, lease)``.

    A reattached lease carries no blobs (``files`` is empty): the consumer reads the files it staged.
    """
    signs.settle_expired()
    with signs.database.read() as conn:
        rows = conn.execute(_LIVE_LEASES, (consumer_kind, external_ref)).fetchall()
    result: list[tuple[str, Lease]] = []
    for row in rows:
        try:
            result.append((row["state"], signs.reattach(row["token"])))
        except LeaseLost:
            continue  # expired or released between the lookup and the reattach
    return result


def hold_all(leases: Iterable[Lease], reason: str = UNCONFIRMED) -> None:
    """Hold every lease. A hold that cannot be recorded is logged; it is never reported as a release."""
    for lease in leases:
        try:
            lease.hold(reason)
        except Exception as exc:  # noqa: BLE001 - the caller's own failure is the one to report
            logger.error("A Sign-in lease could not be held: %s", type(exc).__name__)


def release_all(leases: Iterable[Lease]) -> None:
    """Release every lease the store allows. A held lease stays held until an operator recovers it.

    Every lease gets its release attempt even when one fails; the first unexpected failure is raised afterwards.
    """
    first_error: Exception | None = None
    for lease in leases:
        try:
            lease.release()
        except RuntimeError:  # a held lease (refused) or a stale token (LeaseLost); both keep the row
            logger.info("A Sign-in lease was kept: it is held or no longer owned by this consumer")
        except Exception as exc:  # noqa: BLE001 - the other leases still get their release attempt
            first_error = first_error or exc
    if first_error is not None:
        raise first_error
