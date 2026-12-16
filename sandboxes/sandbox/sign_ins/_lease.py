"""Sign-in leases: acquisition, expiry settlement and the fenced transitions a consumer uses.

A lease is one consumer's bounded use of a Sign-in. An exclusive lease is the Sign-in's only holder; a shared
lease is one of several. Every transition runs in one transaction, settles expiry first, and is fenced by the
lease token: a token that is no longer the live lease of its Sign-in raises ``LeaseLost``.
"""

from __future__ import annotations

import logging
import sqlite3
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from sandbox.providers import titles

from . import _cards, _credentials, _logins, _selection, _store

logger = logging.getLogger(__name__)

AUTOMATIC = "automatic"
LEASE_LOST = "Sign-in lease is no longer held by this consumer. It expired or was recovered."
EXPIRED_HOLD_REASON = "Lease expired before its consumer released it"


class NoSignInAvailable(Exception):
    """No Sign-in of the Provider can be leased now. ``reason`` is a selection reason, never a secret."""

    def __init__(self, provider: str, reason: str, message: str | None = None) -> None:
        super().__init__(message or f"No {provider} Sign-in is available ({reason})")
        self.provider = provider
        self.reason = reason


class SelectedAccountUnavailable(NoSignInAvailable):
    """A launch selected this account and it cannot be leased now. The launch stops before any sandbox exists."""

    def __init__(self, provider: str, account_id: str, account_name: str, reason: str) -> None:
        title = titles()[provider]
        super().__init__(provider, reason, f"The selected {title} account {account_name} is unavailable ({reason}).")
        self.account_id = account_id
        self.account_name = account_name

    def detail(self) -> dict[str, Any]:
        """The ``detail`` of the HTTP 409 for this refusal. Names and a reason, never a credential."""
        return {"code": "sign_in_unavailable", "message": str(self), "provider": self.provider,
                "account_id": self.account_id, "account_name": self.account_name, "reason": self.reason}


class LeaseLost(RuntimeError):
    """The token is not the live lease of its Sign-in: it expired and was dropped, or the Sign-in was recovered."""


@dataclass
class Lease:
    """One consumer's lease. ``files`` holds the Sign-in's blobs; only this lease may read them."""

    token: str
    sign_in_id: str
    account_id: str
    provider: str
    sharing: str
    sign_in_name: str
    account_name: str
    identity: str | None
    consumer_kind: str
    consumer_label: str
    files: dict[str, bytes] = field(repr=False)
    external_ref: str | None = None
    _database: Any = field(default=None, repr=False, compare=False)
    _clock: Callable[[], float] | None = field(default=None, repr=False, compare=False)
    _released: bool = field(default=False, repr=False, compare=False)

    def bind(self, external_ref: str) -> None:
        """Record the sandbox name or id, or the run id, that this lease belongs to."""
        if not isinstance(external_ref, str) or not external_ref:
            raise ValueError("external_ref must be non-empty text")
        with self._database.transaction() as conn:
            bind(conn, self._clock(), self, external_ref)
        self.external_ref = external_ref

    def save(self, files: Mapping[str, bytes]) -> None:
        """Write refreshed blobs back. The lease is kept and the stored copy becomes ``files``."""
        with self._database.transaction() as conn:
            saved = save(conn, self._clock(), self, files)
        self.files = saved

    def release(self) -> None:
        """Give the lease back. Idempotent for this object; a stale token raises ``LeaseLost``."""
        if self._released:
            return
        with self._database.transaction() as conn:
            release(conn, self._clock(), self)
        self._released = True
        self.files = {}

    def hold(self, reason: str) -> None:
        """The consumer cannot confirm its save or its stop: the lease is held, not reusable."""
        with self._database.transaction() as conn:
            hold(conn, self._clock(), self, reason)

    def renew(self, ttl_seconds: float) -> None:
        """Move the expiry forward; never shortens it."""
        with self._database.transaction() as conn:
            renew(conn, self._clock(), self, ttl_seconds)

    def confirm_identity(self, identity: str, identity_label: str) -> None:
        """Record the account this live lease confirmed for its card. A refusal changes nothing."""
        with self._database.transaction() as conn:
            confirm_identity(conn, self._clock(), self, identity, identity_label)
        self.identity = identity


def settle_leases(conn: sqlite3.Connection, now: float) -> int:
    """Apply expiry: exclusive leases become held, shared leases are dropped. Returns the count."""
    rows = _store.expired_leases(conn, now)
    shared_sign_ins: list[str] = []
    for row in rows:
        if row["sharing"] == "exclusive":
            _store.set_lease(conn, row["token"], state="held", until=None, hold_reason=EXPIRED_HOLD_REASON)
            _store.set_sign_in(conn, row["sign_in_id"], state="unknown")
            logger.warning("Sign-in lease expired; the Sign-in is held until an operator recovers it")
        else:
            _store.delete_lease(conn, row["token"])
            shared_sign_ins.append(row["sign_in_id"])
            logger.info("Dropped an expired shared Sign-in lease")
    for sign_in_id in shared_sign_ins:
        _cards.finish_removal(conn, sign_in_id)
    return len(rows)


def settle_all(conn: sqlite3.Connection, now: float) -> int:
    """Every expiry rule, applied before any lease or login decision."""
    return _logins.settle(conn, now) + settle_leases(conn, now)


def _first_eligible(rows: list[sqlite3.Row], lease_map: Mapping[str, list[sqlite3.Row]], now: float
                    ) -> tuple[sqlite3.Row | None, list[str]]:
    """The first eligible row in order, or None with the reason of every row before it that was checked."""
    reasons: list[str] = []
    for row in rows:
        code = _selection.reason(row, lease_map.get(row["id"], []), now)
        if code == _selection.ELIGIBLE:
            return row, reasons
        reasons.append(code)
    return None, reasons


def _choose(conn: sqlite3.Connection, now: float, provider: str, selection: str | None,
            account_id: str | None) -> sqlite3.Row | NoSignInAvailable:
    """The Sign-in row a lease takes, or the reason none can be leased.

    An account takes its first eligible Sign-in in card order. A named selection takes that Sign-in, and automatic
    takes the first eligible Sign-in of the Provider, each with the rules it has always had.
    """
    rows = _store.ordered_sign_ins(conn, provider)
    lease_map = _store.leases_by_sign_in(conn, provider)
    if account_id is not None:
        card = _store.account(conn, account_id)
        if card is None or card["provider"] != provider:
            return NoSignInAvailable(provider, _selection.NOT_FOUND)
        rows = [row for row in rows if row["account_id"] == account_id]
    elif selection not in (None, AUTOMATIC):
        named = next((row for row in rows if row["id"] == selection), None)
        if named is None:
            return NoSignInAvailable(provider, _selection.NOT_FOUND)
        code = _selection.reason(named, lease_map.get(named["id"], []), now)
        return named if code == _selection.ELIGIBLE else NoSignInAvailable(provider, code)
    if not rows:
        return NoSignInAvailable(provider, _selection.NONE_CONFIGURED)
    chosen, reasons = _first_eligible(rows, lease_map, now)
    return chosen if chosen is not None else NoSignInAvailable(provider, _selection.aggregate(reasons))


def acquire(conn: sqlite3.Connection, now: float, *, database: Any, clock: Callable[[], float], provider: str,
            consumer_kind: str, consumer_label: str, selection: str | None, account_id: str | None,
            ttl_seconds: float, external_ref: str | None) -> Lease | NoSignInAvailable:
    """Lease the first eligible Sign-in (automatic), the named one, or an account's first eligible one.

    Returns the reason instead of raising, so the expiry this transaction settled still commits.
    """
    chosen = _choose(conn, now, provider, selection, account_id)
    if isinstance(chosen, NoSignInAvailable):
        return chosen
    token = uuid.uuid4().hex
    _store.put_lease(conn, {
        "token": token, "sign_in_id": chosen["id"], "provider": provider, "sharing": chosen["sharing"],
        "consumer_kind": consumer_kind, "consumer_label": consumer_label, "external_ref": external_ref,
        "state": "active", "until": now + ttl_seconds, "saved_version": None, "hold_reason": None, "created": now,
    })
    return Lease(
        token=token, sign_in_id=chosen["id"], account_id=chosen["account_id"], provider=provider,
        sharing=chosen["sharing"], sign_in_name=chosen["name"], account_name=chosen["account_name"],
        identity=chosen["identity"], consumer_kind=consumer_kind, consumer_label=consumer_label,
        files=_credentials.decode(chosen["credentials"]), external_ref=external_ref,
        _database=database, _clock=clock,
    )


def _current(conn: sqlite3.Connection, lease: Lease) -> sqlite3.Row:
    row = _store.lease(conn, lease.token)
    if row is None or row["sign_in_id"] != lease.sign_in_id:
        raise LeaseLost(LEASE_LOST)
    return row


def bind(conn: sqlite3.Connection, now: float, lease: Lease, external_ref: str) -> None:
    settle_leases(conn, now)
    _current(conn, lease)
    _store.set_lease(conn, lease.token, external_ref=external_ref)


def save(conn: sqlite3.Connection, now: float, lease: Lease, files: Mapping[str, bytes]) -> dict[str, bytes]:
    """Fenced write-back. A held lease may still save, because the consumer may confirm a save late."""
    settle_leases(conn, now)
    _current(conn, lease)
    blobs = _credentials.validate(lease.provider, files)
    row = _store.sign_in(conn, lease.sign_in_id)
    version = row["version"] + 1
    _store.set_sign_in(conn, lease.sign_in_id, credentials=_credentials.encode(blobs), version=version)
    _store.set_lease(conn, lease.token, saved_version=version)
    return {name: value.encode("utf-8") for name, value in blobs.items()}


def release(conn: sqlite3.Connection, now: float, lease: Lease) -> None:
    settle_leases(conn, now)
    row = _current(conn, lease)
    if row["state"] == "held":
        raise RuntimeError("A held Sign-in lease is cleared only by recovering its Sign-in")
    _store.delete_lease(conn, lease.token)
    _cards.finish_removal(conn, lease.sign_in_id)


def hold(conn: sqlite3.Connection, now: float, lease: Lease, reason: str) -> None:
    settle_leases(conn, now)
    row = _current(conn, lease)
    _store.set_lease(conn, lease.token, state="held", until=None, hold_reason=reason)
    if row["sharing"] == "exclusive":
        _store.set_sign_in(conn, lease.sign_in_id, state="unknown")
    logger.warning("Sign-in lease held after an unconfirmed %s", lease.consumer_kind)


def renew(conn: sqlite3.Connection, now: float, lease: Lease, ttl_seconds: float) -> None:
    settle_leases(conn, now)
    row = _current(conn, lease)
    if row["state"] == "held":
        raise RuntimeError("A held Sign-in lease cannot be renewed")
    _store.set_lease(conn, lease.token, until=max(row["until"] or 0.0, now + ttl_seconds))


def confirm_identity(conn: sqlite3.Connection, now: float, lease: Lease, identity: str, identity_label: str) -> None:
    """Fenced: only an active lease records an identity. The card's own identity rules then decide the write."""
    settle_leases(conn, now)
    row = _current(conn, lease)
    if row["state"] != "active":
        raise LeaseLost(LEASE_LOST)
    account = _store.account(conn, _store.sign_in(conn, lease.sign_in_id)["account_id"])
    _credentials.check_identity(conn, account, identity)
    _store.set_account(conn, account["id"], identity=identity, identity_label=identity_label)
