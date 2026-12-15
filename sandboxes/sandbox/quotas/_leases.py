"""Unified Sign-in leases for the Quota Refresher: one lease per Provider Account card per run.

A card is one external account. The refresher leases one eligible Sign-in of each card, checks it on a temporary
copy, saves whatever the check rotated, and releases the lease. A save or read-back that cannot be confirmed holds
the Sign-in until an operator recovers it, because the stored copy may then be older than the check's copy.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from sandbox.sign_ins import Lease, NoSignInAvailable

from ._state import RUN_LEASE

logger = logging.getLogger(__name__)

CONSUMER_KIND = "quota_refresher"
CONSUMER_LABEL = "Quota Refresher"
LEASE_SECONDS = int(RUN_LEASE.total_seconds())
SAVE_FAILED = ("The refreshed credentials could not be saved, so the stored copy may be older than the check's. "
               "Recover the Sign-in in Settings → Providers after checking it.")
READ_FAILED = ("The credentials could not be read back after the check, so the stored copy may be older than "
               "the check's. Recover the Sign-in in Settings → Providers after checking it.")
RELEASE_FAILED = "The Sign-in lease could not be released. Check the Sign-in in Settings → Providers before use."


@dataclass
class Card:
    """A Provider Account card with the eligibility rows of its Sign-ins, in automatic order."""

    id: str
    name: str
    sign_ins: list[dict[str, Any]] = field(default_factory=list)


def cards(signs, provider: str) -> list[Card]:
    """Every card of the Provider in automatic order. A card with no Sign-ins still appears, so the skip is logged."""
    found = {view["id"]: Card(id=view["id"], name=view["name"]) for view in signs.accounts(provider)}
    for row in signs.eligibility(provider):
        card = found.get(row["account_id"])
        if card is not None:  # A card removed between the two reads has no Sign-in left to lease.
            card.sign_ins.append(row)
    return list(found.values())


def acquire(signs, provider: str, card: Card) -> tuple[Lease | None, str]:
    """Lease the card's first eligible Sign-in. Returns (None, reasons) when none of its Sign-ins can be leased now."""
    reasons: list[str] = []
    for row in card.sign_ins:
        if not row["eligible"]:
            reasons.append(row["reason"])
            continue
        try:
            lease = signs.lease(provider, consumer_kind=CONSUMER_KIND, consumer_label=CONSUMER_LABEL,
                                selection=row["id"], ttl_seconds=LEASE_SECONDS)
        except NoSignInAvailable as exc:  # Another consumer took this Sign-in after eligibility was read.
            reasons.append(exc.reason)
            continue
        return lease, ""
    return None, ", ".join(dict.fromkeys(reasons)) or "none_configured"


class ReadBack:
    """The blobs a check left in its temporary copy, read once the check is over. A failed read is recorded."""

    def __init__(self) -> None:
        self.blobs: dict[str, bytes] | None = None
        self.failed = False

    def capture(self, read: Callable[[], Mapping[str, bytes]]) -> None:
        try:
            self.blobs = {name: bytes(value) for name, value in read().items()}
        except Exception:  # noqa: BLE001 - any failure to read back leaves the stored copy uncertain
            self.failed = True


def settle(lease: Lease, read_back: ReadBack) -> str | None:
    """Save what the check rotated, or hold the Sign-in when that cannot be confirmed; then release the lease.

    Returns a credential-safe message for the run row, or None. It never raises, so the lease always ends.
    """
    if read_back.failed:
        return _hold(lease, "read-back failed", READ_FAILED)
    if read_back.blobs is not None and read_back.blobs != lease.files:
        try:
            lease.save(read_back.blobs)
        except Exception as exc:  # noqa: BLE001 - an unconfirmed save holds, whatever its cause
            logger.warning("Quota Refresher could not save a refreshed Sign-in (%s)", type(exc).__name__)
            return _hold(lease, "save failed", SAVE_FAILED)
    try:
        lease.release()
    except Exception as exc:  # noqa: BLE001 - the lease ends on its own time limit if this cannot release it
        logger.warning("Quota Refresher could not release a Sign-in lease (%s)", type(exc).__name__)
        return RELEASE_FAILED
    return None


def _hold(lease: Lease, reason: str, message: str) -> str:
    try:
        lease.hold(f"Quota Refresher {reason}")
    except Exception as exc:  # noqa: BLE001 - the run row still reports the uncertain copy
        logger.error("Quota Refresher could not hold a Sign-in after a %s (%s)", reason, type(exc).__name__)
    logger.warning("Quota Refresher held a Sign-in after a %s", reason)
    return message
