"""The working-copy table: one row per Sign-in lease a sandbox holds, with its Volume slot when it is exclusive.

The partial unique index is the slot's occupancy rule: two rows can never name the same slot of one environment, so a
claim that checks and inserts inside one transaction cannot take a slot another launch holds.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Iterable

SCHEMA_NAME = "sign_in_volumes"
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sign_in_working_copies (
    lease_token TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    environment TEXT NOT NULL,
    slot TEXT NOT NULL DEFAULT '',
    modal_profile TEXT,
    volume TEXT NOT NULL DEFAULT '',
    sign_in_id TEXT NOT NULL,
    sandbox_name TEXT NOT NULL,
    sandbox_app TEXT NOT NULL,
    sandbox_id TEXT,
    bound INTEGER NOT NULL DEFAULT 0,
    held INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_sign_in_working_slot
    ON sign_in_working_copies (environment, provider, slot) WHERE slot <> '';
CREATE INDEX IF NOT EXISTS idx_sign_in_working_sign_in ON sign_in_working_copies (sign_in_id);
"""


def insert(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    columns = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    conn.execute(f"INSERT INTO sign_in_working_copies ({columns}) VALUES ({marks})", tuple(row.values()))


def get(conn: sqlite3.Connection, token: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM sign_in_working_copies WHERE lease_token = ?", (token,)).fetchone()


def every(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM sign_in_working_copies ORDER BY created, lease_token").fetchall()


def occupied_slots(conn: sqlite3.Connection, environment: str, provider: str) -> set[str]:
    rows = conn.execute(
        "SELECT slot FROM sign_in_working_copies WHERE environment = ? AND provider = ? AND slot <> ''",
        (environment, provider),
    ).fetchall()
    return {row["slot"] for row in rows}


def update(conn: sqlite3.Connection, token: str, **fields: Any) -> None:
    assignments = ", ".join(f"{name} = ?" for name in fields)
    conn.execute(f"UPDATE sign_in_working_copies SET {assignments} WHERE lease_token = ?", (*fields.values(), token))


def delete(conn: sqlite3.Connection, token: str) -> None:
    conn.execute("DELETE FROM sign_in_working_copies WHERE lease_token = ?", (token,))


def held_on_volumes(conn: sqlite3.Connection, provider: str, volumes: Iterable[str]) -> list[sqlite3.Row]:
    names = [name for name in volumes if name]
    if not names:
        return []
    marks = ", ".join("?" for _ in names)
    return conn.execute(
        f"SELECT * FROM sign_in_working_copies WHERE provider = ? AND volume IN ({marks}) ORDER BY created",
        (provider, *names),
    ).fetchall()
