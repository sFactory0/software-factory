"""Read-only browsing of factory.db for the Factory Dashboard's Database page (ADR 0229).

Every read runs in one read transaction on the Factory Backend's own FactoryDatabase (ADR 0175), with ``query_only`` set
on its connection, so the browser cannot write. Table and column names come from SQLite's catalogue, never from the
request, and quoted identifiers keep an unusual name from changing a statement. A table created WITHOUT ROWID has no
rowid to address a row by, so it is not listed.
"""

from __future__ import annotations

from typing import Any

from sandbox.factory_db import FactoryDatabase

from ._cells import PREVIEW_CHARS, RESPONSE_BYTES, DETAIL_WINDOW_BYTES, detail, json_size, preview, read_value
from ._policy import is_masked_column

ROW_LIMIT = 50
_RESERVED_BYTES = 16 * 1024  # room for the envelope and the column list on every page


class UnknownTable(LookupError):
    """The name is not a table of factory.db."""


class UnknownColumn(LookupError):
    """The name is not a column of the table."""


class UnknownRow(LookupError):
    """No row of the table has this rowid."""


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _read_only(conn) -> None:
    conn.execute("PRAGMA query_only = ON")


def _table_names(conn) -> list[str]:
    rows = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT GLOB 'sqlite_*' ORDER BY name"
    ).fetchall()
    return [str(row["name"]) for row in rows if "WITHOUT ROWID" not in str(row["sql"] or "").upper()]


def _checked_table(conn, table: str) -> str:
    if table not in _table_names(conn):
        raise UnknownTable(table)
    return table


def _columns(conn, table: str) -> list[dict[str, Any]]:
    return [
        {
            "name": str(row["name"]),
            "type": str(row["type"] or ""),
            "primary_key": int(row["pk"]) > 0,
            "masked": is_masked_column(table, str(row["name"])),
        }
        for row in conn.execute(f"PRAGMA table_info({_quote(table)})").fetchall()
    ]


def _count(conn, table: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) FROM {_quote(table)}").fetchone()[0])


def _record_name(table: str, row) -> str | None:
    return str(row["name"]) if table == "singletons" else None


def overview(database: FactoryDatabase) -> dict[str, Any]:
    """Every browsable table with its row count, and the limits every other response keeps."""
    with database.read() as conn:
        _read_only(conn)
        tables = [{"name": name, "row_count": _count(conn, name)} for name in _table_names(conn)]
    return {
        "database": database.path.name,
        "tables": tables,
        "limits": {
            "rows_per_page": ROW_LIMIT,
            "preview_chars": PREVIEW_CHARS,
            "detail_window_bytes": DETAIL_WINDOW_BYTES,
            "response_bytes": RESPONSE_BYTES,
        },
    }


def table_page(database: FactoryDatabase, table: str, *, offset: int = 0, limit: int = ROW_LIMIT) -> dict[str, Any]:
    """One page of rows, newest first, cut short so the response stays within RESPONSE_BYTES."""
    with database.read() as conn:
        _read_only(conn)
        name = _checked_table(conn, table)
        columns = _columns(conn, name)
        names = [column["name"] for column in columns]
        row_count = _count(conn, name)
        fetched = conn.execute(
            f"SELECT rowid AS __rowid, * FROM {_quote(name)} ORDER BY rowid DESC LIMIT ? OFFSET ?",
            (min(limit, ROW_LIMIT), offset),
        ).fetchall()
        budget = RESPONSE_BYTES - _RESERVED_BYTES - json_size(columns)
        rows: list[dict[str, Any]] = []
        used = 0
        for raw in fetched:
            record = _record_name(name, raw)
            encoded = {
                "rowid": int(raw["__rowid"]),
                "cells": [preview(read_value(name, column, raw[column], record)) for column in names],
            }
            size = json_size(encoded)
            if rows and used + size > budget:
                break
            rows.append(encoded)
            used += size
    next_offset = offset + len(rows)
    return {
        "table": name,
        "row_count": row_count,
        "columns": columns,
        "rows": rows,
        "offset": offset,
        "limit": min(limit, ROW_LIMIT),
        "next_offset": next_offset if next_offset < row_count else None,
    }


def cell_detail(
    database: FactoryDatabase,
    table: str,
    rowid: int,
    column: str,
    *,
    offset: int = 0,
) -> dict[str, Any]:
    """One value in full, or the window of it at byte ``offset`` when it is larger than a window."""
    with database.read() as conn:
        _read_only(conn)
        name = _checked_table(conn, table)
        if column not in [item["name"] for item in _columns(conn, name)]:
            raise UnknownColumn(column)
        selected = _quote(column) if name != "singletons" or column == "name" else f"{_quote(column)}, name"
        row = conn.execute(f"SELECT {selected} FROM {_quote(name)} WHERE rowid = ?", (rowid,)).fetchone()
        if row is None:
            raise UnknownRow(str(rowid))
        value = read_value(name, column, row[column], _record_name(name, row))
    return {"table": name, "rowid": rowid, "column": column, **detail(value, max(offset, 0))}


__all__ = [
    "ROW_LIMIT",
    "UnknownColumn",
    "UnknownRow",
    "UnknownTable",
    "cell_detail",
    "overview",
    "table_page",
]
