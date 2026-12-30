"""The Sign-in service: one facade over the modules, one store transaction per operation.

Every operation settles expiry first, then makes its decision and its writes inside the same transaction.
Failures use these classes: ``KeyError`` for an unknown id, ``ValueError`` for invalid input, and
``RuntimeError`` for a state conflict. ``NoSignInAvailable`` is the launch-time reason, never a route error.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable, Mapping

from sandbox.factory_db import FactoryDatabase

from . import _cards, _credentials, _lease, _logins, _schema, _store, _views
from ._lease import Lease, LeaseLost, NoSignInAvailable
from ._store import CONSUMER_KINDS

logger = logging.getLogger(__name__)


def _wall_clock() -> float:
    return time.time()


def _check_lease_request(provider: Any, consumer_kind: Any, consumer_label: Any, selection: Any, account_id: Any,
                         ttl_seconds: Any, external_ref: Any) -> None:
    _cards.require_provider(provider)
    if consumer_kind not in CONSUMER_KINDS:
        raise ValueError("Unknown consumer kind")
    if not isinstance(consumer_label, str) or not consumer_label.strip():
        raise ValueError("consumer_label must be non-empty text")
    if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)) or ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be a positive number")
    if selection is not None and (not isinstance(selection, str) or not selection):
        raise ValueError("selection must be a Sign-in id or automatic")
    if account_id is not None and (not isinstance(account_id, str) or not account_id):
        raise ValueError("account_id must be non-empty text")
    if selection is not None and account_id is not None:
        raise ValueError("Give a selection or an account_id, not both")
    if external_ref is not None and not isinstance(external_ref, str):
        raise ValueError("external_ref must be text")


class SignIns:
    """The Factory Host's Sign-ins over one ``FactoryDatabase``. ``clock`` makes expiry testable."""

    def __init__(self, database: FactoryDatabase | str | Path, *, clock: Callable[[], float] | None = None) -> None:
        self.database = FactoryDatabase.coerce(database)
        self.database.register_schema(_schema.SCHEMA_NAME, _schema.SCHEMA_SQL, migrate=_schema.migrate_legacy)
        self._clock = clock or _wall_clock

    def now(self) -> float:
        return self._clock()

    def _write(self, operation: Callable[[sqlite3.Connection, float], Any]) -> Any:
        with self.database.transaction() as conn:
            now = self._clock()
            _lease.settle_all(conn, now)
            return operation(conn, now)

    def _read(self, operation: Callable[[sqlite3.Connection, float], Any]) -> Any:
        """A read transaction, unless an expiry is due: then a write settles it first, so no view is stale."""
        with self.database.read() as conn:
            now = self._clock()
            if not _store.expiry_due(conn, now):
                return operation(conn, now)
        return self._write(operation)

    @staticmethod
    def _with_card(conn: sqlite3.Connection, now: float, account_id: str, change: Callable[[], Any]) -> dict:
        """Apply a removal or recovery and return the card's view, or its last view once the card is gone."""
        snapshot = _views.account(conn, account_id, now)
        change()
        return _views.account_or_snapshot(conn, account_id, now, snapshot)

    # Reads -------------------------------------------------------------------------------------

    def accounts(self, provider: str | None = None) -> list[dict]:
        if provider is not None:
            _cards.require_provider(provider)
        return self._read(lambda conn, now: _views.accounts(conn, provider, now))

    def account(self, account_id: str) -> dict:
        return self._read(lambda conn, now: _views.account(conn, account_id, now))

    def sign_in(self, sign_in_id: str) -> dict:
        return self._read(lambda conn, now: _views.sign_in_context(conn, sign_in_id))

    def eligibility(self, provider: str) -> list[dict]:
        _cards.require_provider(provider)
        return self._read(lambda conn, now: _views.eligibility(conn, provider, now))

    def credential_files(self, sign_in_id: str) -> dict[str, bytes]:
        """The stored credential blobs of a Sign-in, for a consumer staging a live lease."""
        def op(conn: sqlite3.Connection, now: float) -> dict[str, bytes]:
            row = _store.sign_in(conn, sign_in_id)
            if row is None:
                raise KeyError(sign_in_id)
            return _credentials.decode(row["credentials"])

        return self._read(op)

    # Provider Accounts and Sign-ins ------------------------------------------------------------

    def create_account(self, provider: str, name: str) -> dict:
        return self._write(lambda conn, now: _views.account(
            conn, _cards.create_account(conn, now, provider, name), now))

    def rename_account(self, account_id: str, name: str) -> dict:
        def op(conn: sqlite3.Connection, now: float) -> dict:
            _cards.rename_account(conn, account_id, name)
            return _views.account(conn, account_id, now)
        return self._write(op)

    def rename_sign_in(self, sign_in_id: str, name: str) -> dict:
        def op(conn: sqlite3.Connection, now: float) -> dict:
            account_id = _views.sign_in_context(conn, sign_in_id)["account_id"]
            _cards.rename_sign_in(conn, sign_in_id, name)
            return _views.account(conn, account_id, now)
        return self._write(op)

    def set_primary(self, account_id: str) -> dict:
        def op(conn: sqlite3.Connection, now: float) -> dict:
            _cards.set_primary(conn, account_id)
            return _views.account(conn, account_id, now)
        return self._write(op)

    def add_sign_in(self, account_id: str) -> dict:
        def op(conn: sqlite3.Connection, now: float) -> dict:
            _cards.add_sign_in(conn, now, account_id)
            return _views.account(conn, account_id, now)
        return self._write(op)

    def remove_sign_in(self, sign_in_id: str) -> dict:
        def op(conn: sqlite3.Connection, now: float) -> dict:
            account_id = _views.sign_in_context(conn, sign_in_id)["account_id"]
            return self._with_card(conn, now, account_id, lambda: _cards.remove_sign_in(conn, now, sign_in_id))
        return self._write(op)

    def remove_account(self, account_id: str) -> dict:
        def op(conn: sqlite3.Connection, now: float) -> dict:
            return self._with_card(conn, now, account_id, lambda: _cards.remove_account(conn, now, account_id))
        return self._write(op)

    def recover(self, sign_in_id: str) -> dict:
        def op(conn: sqlite3.Connection, now: float) -> dict:
            account_id = _views.sign_in_context(conn, sign_in_id)["account_id"]
            return self._with_card(conn, now, account_id, lambda: _cards.recover(conn, sign_in_id))
        return self._write(op)

    # Login attempts ----------------------------------------------------------------------------

    def begin_login(self, sign_in_id: str) -> dict:
        return self._write(lambda conn, now: _logins.begin(conn, now, sign_in_id))

    def login_attempt(self, sign_in_id: str) -> dict | None:
        return self._read(lambda conn, now: _logins.poll(conn, sign_in_id))

    def cancel_login(self, sign_in_id: str) -> dict | None:
        return self._write(lambda conn, now: _logins.cancel(conn, now, sign_in_id))

    def update_login(self, sign_in_id: str, attempt_id: str, **changes: Any) -> dict:
        return self._write(lambda conn, now: _logins.update(conn, now, sign_in_id, attempt_id, changes))

    def claim_code_exchange(self, sign_in_id: str, attempt_id: str) -> dict:
        return self._write(lambda conn, now: _logins.claim_exchange(conn, now, sign_in_id, attempt_id))

    def fail_login(self, sign_in_id: str, attempt_id: str, detail: str) -> dict | None:
        return self._write(lambda conn, now: _logins.fail(conn, now, sign_in_id, attempt_id, detail))

    def set_login_secret(self, sign_in_id: str, attempt_id: str, secret: Mapping[str, Any]) -> None:
        self._write(lambda conn, now: _logins.set_secret(conn, now, sign_in_id, attempt_id, secret))

    def login_secret(self, sign_in_id: str, attempt_id: str) -> dict[str, Any]:
        return self._read(lambda conn, now: _logins.secret(conn, now, sign_in_id, attempt_id))

    def publish_login(self, sign_in_id: str, attempt_id: str, files: Mapping[str, bytes],
                      identity: str | None, identity_label: str | None = None) -> dict:
        return self._write(lambda conn, now: _credentials.publish(
            conn, now, sign_in_id, attempt_id, files, identity, identity_label))

    # Direct writes and state -------------------------------------------------------------------

    def set_credentials(self, sign_in_id: str, files: Mapping[str, bytes], identity: str | None = None,
                        account_hint: str | None = None) -> dict:
        def op(conn: sqlite3.Connection, now: float) -> dict:
            account_id = _credentials.set_credentials(conn, now, sign_in_id, files, identity, account_hint)
            return _views.account(conn, account_id, now)
        return self._write(op)

    def mark_sign_in_required(self, sign_in_id: str) -> dict:
        def op(conn: sqlite3.Connection, now: float) -> dict:
            account_id = _credentials.mark_required(conn, sign_in_id)
            return _views.account(conn, account_id, now)
        return self._write(op)

    # Leases ------------------------------------------------------------------------------------

    def reattach(self, token: str) -> Lease:
        """The live lease for ``token``, without credential blobs; a reattaching consumer reads its staged files.

        Raises ``LeaseLost`` once the lease was released, expired as a shared lease, or cleared by recovery.
        """
        if not isinstance(token, str) or not token:
            raise ValueError("token must be non-empty text")

        def op(conn: sqlite3.Connection, now: float) -> Lease:
            row = _store.lease(conn, token)
            sign_in = _store.sign_in(conn, row["sign_in_id"]) if row is not None else None
            account = _store.account(conn, sign_in["account_id"]) if sign_in is not None else None
            if row is None or sign_in is None or account is None:
                raise LeaseLost(_lease.LEASE_LOST)
            return Lease(
                token=row["token"], sign_in_id=row["sign_in_id"], account_id=sign_in["account_id"],
                provider=row["provider"], sharing=row["sharing"], sign_in_name=sign_in["name"],
                account_name=account["name"], identity=account["identity"],
                consumer_kind=row["consumer_kind"], consumer_label=row["consumer_label"], files={},
                external_ref=row["external_ref"], _database=self.database, _clock=self._clock,
            )

        return self._read(op)

    def lease(self, provider: str, *, consumer_kind: str, consumer_label: str, selection: str | None = None,
              account_id: str | None = None, ttl_seconds: float, external_ref: str | None = None) -> Lease:
        """Lease the named Sign-in (``selection``), the first eligible one of an account (``account_id``), or,
        with neither, the Provider's first eligible Sign-in (automatic). Give at most one of the first two."""
        _check_lease_request(provider, consumer_kind, consumer_label, selection, account_id, ttl_seconds,
                             external_ref)
        result = self._write(lambda conn, now: _lease.acquire(
            conn, now, database=self.database, clock=self._clock, provider=provider,
            consumer_kind=consumer_kind, consumer_label=consumer_label, selection=selection, account_id=account_id,
            ttl_seconds=ttl_seconds, external_ref=external_ref,
        ))
        if isinstance(result, NoSignInAvailable):
            raise result
        return result

    def settle_expired(self, now: float | None = None) -> int:
        with self.database.transaction() as conn:
            return _lease.settle_leases(conn, self._clock() if now is None else float(now))

    def seed_from_environment(self, environ: Mapping[str, str] | None = None) -> None:
        _schema.seed_from_environment(self.database, os.environ if environ is None else environ, self._clock)


def sign_ins() -> SignIns:
    """The process service over the Factory Host database. The environment is seeded on first use."""
    from sandbox.apps._store import get_default_store

    service = SignIns(get_default_store().database)
    try:
        service.seed_from_environment()
    except ValueError as exc:
        logger.warning("Sign-in environment seeding skipped: %s", exc)
    return service
