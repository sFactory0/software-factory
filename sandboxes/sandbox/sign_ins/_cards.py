"""Provider Account and Sign-in lifecycle: create, rename, set primary, add, remove and recover.

Removal never revokes provider access. It sets ``removal_pending`` at once, so no new lease is granted, and
the row is deleted when its last active or held lease ends. A card with no Sign-ins is deleted.
"""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from sandbox.providers import ids as provider_ids, sharing_of

from . import _logins, _store

NAME_LIMIT = 80
SHARED_SIGN_IN_NAME = "Sign-in"


def clean_name(name: Any) -> str:
    text = name.strip() if isinstance(name, str) else ""
    if not text or len(text) > NAME_LIMIT:
        raise ValueError(f"Name must be 1 to {NAME_LIMIT} characters")
    return text


def require_provider(provider: Any) -> str:
    if provider not in provider_ids():
        raise ValueError("Unsupported Provider")
    return provider


def _fetch_account(conn: sqlite3.Connection, account_id: str) -> sqlite3.Row:
    row = _store.account(conn, account_id)
    if row is None:
        raise KeyError(account_id)
    return row


def _fetch_sign_in(conn: sqlite3.Connection, sign_in_id: str) -> sqlite3.Row:
    row = _store.sign_in(conn, sign_in_id)
    if row is None:
        raise KeyError(sign_in_id)
    return row


def create_account(conn: sqlite3.Connection, now: float, provider: str, name: str) -> str:
    """A new card at the end of the automatic order, with its first Sign-in (unsigned)."""
    require_provider(provider)
    name = clean_name(name)
    top = _store.max_rank(conn, provider)
    account_id = uuid.uuid4().hex
    _store.put_account(conn, {
        "id": account_id, "provider": provider, "name": name, "identity": None, "identity_label": None,
        "primary_rank": 0.0 if top is None else top + 1, "removal_pending": 0, "created": now,
    })
    new_sign_in(conn, now, account_id, provider)
    return account_id


def new_sign_in(conn: sqlite3.Connection, now: float, account_id: str, provider: str) -> str:
    """One unsigned Sign-in: "Sign-in N" for an exclusive card, the one "Sign-in" for a shared card."""
    if sharing_of(provider) == "shared":
        name, sequence = SHARED_SIGN_IN_NAME, 1
    else:
        sequence = _store.next_sequence(conn, account_id)
        name = f"Sign-in {sequence}"
    sign_in_id = uuid.uuid4().hex
    _store.put_sign_in(conn, {
        "id": sign_in_id, "account_id": account_id, "provider": provider, "name": name,
        "sharing": sharing_of(provider), "state": "unsigned", "credentials": "{}", "version": 0,
        "account_hint": None, "removal_pending": 0, "quota_key": None, "instance_id": None,
        "login": None, "login_secret": None, "login_until": None, "sequence": sequence, "created": now,
    })
    return sign_in_id


def rename_account(conn: sqlite3.Connection, account_id: str, name: str) -> None:
    _fetch_account(conn, account_id)
    _store.set_account(conn, account_id, name=clean_name(name))


def rename_sign_in(conn: sqlite3.Connection, sign_in_id: str, name: str) -> None:
    _fetch_sign_in(conn, sign_in_id)
    _store.set_sign_in(conn, sign_in_id, name=clean_name(name))


def set_primary(conn: sqlite3.Connection, account_id: str) -> None:
    """Move the card in front of every other card of its Provider in automatic order."""
    row = _fetch_account(conn, account_id)
    if row["removal_pending"]:
        raise RuntimeError("Account is being removed")
    lowest = _store.min_rank(conn, row["provider"])
    _store.set_account(conn, account_id, primary_rank=(0.0 if lowest is None else lowest) - 1)


def add_sign_in(conn: sqlite3.Connection, now: float, account_id: str) -> str:
    """A further exclusive Sign-in on a card that already has an identity."""
    row = _fetch_account(conn, account_id)
    if sharing_of(row["provider"]) == "shared":
        raise RuntimeError("A shared Provider holds one Sign-in per account")
    if row["removal_pending"]:
        raise RuntimeError("Account is being removed")
    if row["identity"] is None:
        raise RuntimeError("Sign in to this account before adding another Sign-in")
    return new_sign_in(conn, now, account_id, row["provider"])


def _mark_removal(conn: sqlite3.Connection, now: float, row: sqlite3.Row) -> None:
    _logins.cancel(conn, now, row["id"])
    _store.set_sign_in(conn, row["id"], removal_pending=1)


def remove_sign_in(conn: sqlite3.Connection, now: float, sign_in_id: str) -> str:
    """Remove one Sign-in; a shared Sign-in is its whole card. Returns the card id."""
    row = _fetch_sign_in(conn, sign_in_id)
    if sharing_of(row["provider"]) == "shared":
        return remove_account(conn, now, row["account_id"])
    _mark_removal(conn, now, row)
    finish_removal(conn, sign_in_id)
    _refresh_card(conn, row["account_id"])
    return row["account_id"]


def remove_account(conn: sqlite3.Connection, now: float, account_id: str) -> str:
    """Remove every Sign-in of a card; idle ones go at once, leased ones at their last release."""
    _fetch_account(conn, account_id)
    sign_in_rows = _store.sign_ins_of_account(conn, account_id)
    for row in sign_in_rows:
        _mark_removal(conn, now, row)
    _store.set_account(conn, account_id, removal_pending=1)
    for row in sign_in_rows:
        finish_removal(conn, row["id"])
    _refresh_card(conn, account_id)
    return account_id


def finish_removal(conn: sqlite3.Connection, sign_in_id: str) -> bool:
    """Delete a removal-pending Sign-in once no lease holds it. Deleting the last one deletes the card."""
    row = _store.sign_in(conn, sign_in_id)
    if row is None or not row["removal_pending"] or _store.lease_count(conn, sign_in_id):
        return False
    _store.delete_sign_in(conn, sign_in_id)
    _refresh_card(conn, row["account_id"])
    return True


def _refresh_card(conn: sqlite3.Connection, account_id: str) -> None:
    """Delete a card with no Sign-ins; otherwise it is removal-pending when every Sign-in is."""
    card = _store.account(conn, account_id)
    if card is None:
        return
    rows = _store.sign_ins_of_account(conn, account_id)
    if not rows:
        _store.delete_account(conn, account_id)
        return
    flag = 1 if all(row["removal_pending"] for row in rows) else 0
    if card["removal_pending"] != flag:
        _store.set_account(conn, account_id, removal_pending=flag)


def recover(conn: sqlite3.Connection, sign_in_id: str) -> str:
    """Operator recovery after an unconfirmed stop: clear the held leases. An unknown Sign-in becomes ready again.

    A shared Sign-in stays ready, but its held lease must still be cleared so that removal can finish.
    """
    row = _fetch_sign_in(conn, sign_in_id)
    leases = _store.leases_by_sign_in(conn, row["provider"]).get(sign_in_id, [])
    held = any(lease["state"] == "held" for lease in leases)
    if row["state"] != "unknown" and not held:
        raise RuntimeError("Only a Sign-in held by an unconfirmed stop needs recovery")
    _store.delete_held_leases(conn, sign_in_id)
    if row["state"] == "unknown":
        _store.set_sign_in(conn, sign_in_id, state="ready")
    finish_removal(conn, sign_in_id)
    return row["account_id"]
