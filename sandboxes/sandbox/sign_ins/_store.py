"""SQL reads and writes for provider accounts, Sign-ins, leases and settings.

Every function takes the connection of an open transaction, so the caller owns the transaction
boundary. This module holds no clock, no network and no credential decoding.
"""

from __future__ import annotations

import sqlite3
from typing import Any

SHARING = ("exclusive", "shared")
CONSUMER_KINDS = (
    "modal_sandbox", "openshell_sandbox", "docker_sandbox", "automation_run", "quota_refresher", "host_refresh",
    "writing_model",
)
# Consumer kind of a lease carried over from a pre-unification reservation; not accepted by new leases.
LEGACY_CONSUMER_KIND = "legacy"

_ACCOUNT_FIELDS = frozenset({"name", "identity", "identity_label", "primary_rank", "removal_pending"})
_SIGN_IN_FIELDS = frozenset({
    "name", "state", "credentials", "version", "account_hint", "removal_pending",
    "login", "login_secret", "login_until",
})
_LEASE_FIELDS = frozenset({"state", "until", "saved_version", "hold_reason", "external_ref"})
_TABLES = {
    "provider_accounts": ("id", _ACCOUNT_FIELDS),
    "sign_ins": ("id", _SIGN_IN_FIELDS),
    "sign_in_leases": ("token", _LEASE_FIELDS),
}
_ORDERED_SIGN_INS = (
    "SELECT s.*, a.primary_rank AS primary_rank, a.name AS account_name, a.identity AS identity, "
    "a.identity_label AS identity_label, a.removal_pending AS account_removal_pending "
    "FROM sign_ins s JOIN provider_accounts a ON a.id = s.account_id"
)


def _insert(conn: sqlite3.Connection, table: str, row: dict[str, Any]) -> None:
    columns = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", tuple(row.values()))


def _update(conn: sqlite3.Connection, table: str, key: str, fields: dict[str, Any]) -> None:
    key_column, allowed = _TABLES[table]
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unknown column for {table}: {sorted(unknown)}")
    if fields:
        assignments = ", ".join(f"{name}=?" for name in fields)
        conn.execute(f"UPDATE {table} SET {assignments} WHERE {key_column}=?", (*fields.values(), key))


# Provider accounts (cards) ---------------------------------------------------------------------

def account(conn: sqlite3.Connection, account_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM provider_accounts WHERE id=?", (account_id,)).fetchone()


def accounts(conn: sqlite3.Connection, provider: str | None = None) -> list[sqlite3.Row]:
    """Cards in automatic order within each Provider."""
    where, args = ("WHERE provider=?", (provider,)) if provider is not None else ("", ())
    return conn.execute(
        f"SELECT * FROM provider_accounts {where} ORDER BY provider, primary_rank, created, rowid", args,
    ).fetchall()


def max_rank(conn: sqlite3.Connection, provider: str) -> float | None:
    row = conn.execute("SELECT MAX(primary_rank) FROM provider_accounts WHERE provider=?", (provider,)).fetchone()
    return row[0]


def min_rank(conn: sqlite3.Connection, provider: str) -> float | None:
    row = conn.execute("SELECT MIN(primary_rank) FROM provider_accounts WHERE provider=?", (provider,)).fetchone()
    return row[0]


def put_account(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    _insert(conn, "provider_accounts", row)


def set_account(conn: sqlite3.Connection, account_id: str, **fields: Any) -> None:
    _update(conn, "provider_accounts", account_id, fields)


def delete_account(conn: sqlite3.Connection, account_id: str) -> None:
    conn.execute("DELETE FROM provider_accounts WHERE id=?", (account_id,))
    conn.execute("DELETE FROM sign_in_settings WHERE key=?", (f"sequence:{account_id}",))


# Sign-ins ----------------------------------------------------------------------------------------

def sign_in(conn: sqlite3.Connection, sign_in_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM sign_ins WHERE id=?", (sign_in_id,)).fetchone()


def sign_ins_of_account(conn: sqlite3.Connection, account_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM sign_ins WHERE account_id=? ORDER BY sequence, rowid", (account_id,),
    ).fetchall()


def ordered_sign_ins(conn: sqlite3.Connection, provider: str | None = None) -> list[sqlite3.Row]:
    """Sign-ins with their card's fields, in automatic order: card primary_rank, then creation order."""
    where, args = ("WHERE s.provider=?", (provider,)) if provider is not None else ("", ())
    return conn.execute(
        f"{_ORDERED_SIGN_INS} {where} ORDER BY s.provider, a.primary_rank, s.created, s.rowid", args,
    ).fetchall()


def put_sign_in(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    _insert(conn, "sign_ins", row)


def set_sign_in(conn: sqlite3.Connection, sign_in_id: str, **fields: Any) -> None:
    _update(conn, "sign_ins", sign_in_id, fields)


def delete_sign_in(conn: sqlite3.Connection, sign_in_id: str) -> None:
    conn.execute("DELETE FROM sign_ins WHERE id=?", (sign_in_id,))


def expiry_due(conn: sqlite3.Connection, now: float) -> bool:
    """True when a lease or a login hold has passed its end and must be settled by a write."""
    row = conn.execute(
        "SELECT 1 FROM sign_in_leases WHERE state='active' AND until IS NOT NULL AND until <= ? "
        "UNION ALL SELECT 1 FROM sign_ins WHERE login_until IS NOT NULL AND login_until <= ? LIMIT 1",
        (now, now),
    ).fetchone()
    return row is not None


def login_holds_due(conn: sqlite3.Connection, now: float) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, login FROM sign_ins WHERE login_until IS NOT NULL AND login_until <= ?", (now,),
    ).fetchall()


def identity_owner(conn: sqlite3.Connection, provider: str, identity: str, except_account: str) -> str | None:
    row = conn.execute(
        "SELECT id FROM provider_accounts WHERE provider=? AND identity=? AND id<>?",
        (provider, identity, except_account),
    ).fetchone()
    return row[0] if row else None


# Leases ------------------------------------------------------------------------------------------

def lease(conn: sqlite3.Connection, token: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM sign_in_leases WHERE token=?", (token,)).fetchone()


def leases(conn: sqlite3.Connection, provider: str | None = None) -> list[sqlite3.Row]:
    where, args = ("WHERE provider=?", (provider,)) if provider is not None else ("", ())
    return conn.execute(f"SELECT * FROM sign_in_leases {where} ORDER BY created, rowid", args).fetchall()


def leases_by_sign_in(conn: sqlite3.Connection, provider: str | None = None) -> dict[str, list[sqlite3.Row]]:
    grouped: dict[str, list[sqlite3.Row]] = {}
    for row in leases(conn, provider):
        grouped.setdefault(row["sign_in_id"], []).append(row)
    return grouped


def expired_leases(conn: sqlite3.Connection, now: float) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM sign_in_leases WHERE state='active' AND until IS NOT NULL AND until <= ? "
        "ORDER BY created, rowid",
        (now,),
    ).fetchall()


def lease_count(conn: sqlite3.Connection, sign_in_id: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM sign_in_leases WHERE sign_in_id=?", (sign_in_id,)).fetchone()[0]


def put_lease(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    _insert(conn, "sign_in_leases", row)


def set_lease(conn: sqlite3.Connection, token: str, **fields: Any) -> None:
    _update(conn, "sign_in_leases", token, fields)


def delete_lease(conn: sqlite3.Connection, token: str) -> None:
    conn.execute("DELETE FROM sign_in_leases WHERE token=?", (token,))


def delete_held_leases(conn: sqlite3.Connection, sign_in_id: str) -> None:
    conn.execute("DELETE FROM sign_in_leases WHERE sign_in_id=? AND state='held'", (sign_in_id,))


# Settings ----------------------------------------------------------------------------------------

def setting(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM sign_in_settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def put_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO sign_in_settings(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def next_sequence(conn: sqlite3.Connection, account_id: str) -> int:
    """Issue the next "Sign-in N" number for a card. Numbers are never reissued, even after removal."""
    current = int(setting(conn, f"sequence:{account_id}") or 0) + 1
    put_setting(conn, f"sequence:{account_id}", str(current))
    return current
