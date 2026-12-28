"""Browsing factory.db for the Factory Database page: masking, bounded pages and windows (ADR 0229)."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from sandbox.factory_database import (
    ROW_LIMIT,
    UnknownColumn,
    UnknownRow,
    UnknownTable,
    cell_detail,
    mask_text,
    overview,
    table_page,
)
from sandbox.factory_database import _browse
from sandbox.factory_database._policy import MASK
from sandbox.factory_db import FactoryDatabase
import pytest

pytestmark = pytest.mark.slow_sandbox

SCHEMA = """
CREATE TABLE IF NOT EXISTS sign_ins (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    credentials TEXT NOT NULL DEFAULT '{}',
    login TEXT,
    login_secret TEXT,
    account_hint TEXT
);
CREATE TABLE IF NOT EXISTS launches (
    request_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS singletons (
    name TEXT PRIMARY KEY,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS factory_project_records (
    path TEXT PRIMARY KEY,
    content BLOB NOT NULL,
    sha TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS without_rowid_table (k TEXT PRIMARY KEY) WITHOUT ROWID;
"""


class FactoryDatabaseBrowseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = FactoryDatabase(Path(directory.name) / "factory.db")
        self.database.register_schema("factory-database-browse-test", SCHEMA)

    def _write(self, sql: str, params: tuple = ()) -> int:
        with self.database.transaction() as conn:
            return int(conn.execute(sql, params).lastrowid)

    def _write_many(self, sql: str, rows: list[tuple]) -> None:
        with self.database.transaction() as conn:
            conn.executemany(sql, rows)

    def _seed_sign_in(self) -> None:
        self._write(
            "INSERT INTO sign_ins VALUES (?, ?, ?, ?, ?, ?)",
            ("s1", "Codex main", json.dumps({"access_token": "tok-plain", "plan": "pro"}), "login-handle", "secret-login", "...abcd"),
        )

    def _seed_host_records(self) -> tuple[int, int]:
        credentials = {
            "seeded": ["gh_token"],
            "entries": {
                "gh_token": {"value": "ghp_abcdefghijklmnopqrstuvwxyz0123", "imported": True},
                "timezone": {"value": "UTC", "imported": False},
            },
        }
        secret_rowid = self._write(
            "INSERT INTO singletons VALUES (?, ?, ?)", ("host_credentials", "2026-12-21T00:00:00Z", json.dumps(credentials))
        )
        settings_rowid = self._write(
            "INSERT INTO singletons VALUES (?, ?, ?)",
            ("host_settings", "2026-12-21T00:00:00Z", json.dumps({"entries": {"timezone": {"value": "UTC"}}})),
        )
        return secret_rowid, settings_rowid

    def test_the_overview_lists_user_tables_with_their_counts_and_no_rowidless_table(self):
        self._seed_sign_in()
        result = overview(self.database)
        names = [table["name"] for table in result["tables"]]
        self.assertIn("sign_ins", names)
        self.assertNotIn("without_rowid_table", names)
        self.assertFalse(any(name.startswith("sqlite_") for name in names))
        counts = {table["name"]: table["row_count"] for table in result["tables"]}
        self.assertEqual(counts["sign_ins"], 1)
        self.assertEqual(result["database"], "factory.db")
        self.assertEqual(result["limits"]["rows_per_page"], ROW_LIMIT)

    def test_a_table_page_masks_credential_columns_and_keeps_visible_ones(self):
        self._seed_sign_in()
        page = table_page(self.database, "sign_ins")
        flags = {column["name"]: column["masked"] for column in page["columns"]}
        self.assertEqual(
            flags,
            {"id": False, "name": False, "credentials": True, "login": True, "login_secret": True, "account_hint": False},
        )
        cells = dict(zip((column["name"] for column in page["columns"]), page["rows"][0]["cells"]))
        self.assertEqual(cells["credentials"], {"kind": "masked"})
        self.assertEqual(cells["login"], {"kind": "masked"})
        self.assertEqual(cells["login_secret"], {"kind": "masked"})
        self.assertEqual(cells["account_hint"], {"kind": "text", "value": "...abcd", "bytes": 7, "truncated": False})
        self.assertEqual(cells["name"]["value"], "Codex main")
        serialized = json.dumps(page)
        self.assertNotIn("tok-plain", serialized)
        self.assertNotIn("secret-login", serialized)
        self.assertNotIn("login-handle", serialized)

    def test_a_credential_record_is_masked_leaf_by_leaf_while_settings_keep_their_values(self):
        secret_rowid, settings_rowid = self._seed_host_records()
        secret = cell_detail(self.database, "singletons", secret_rowid, "data_json")
        self.assertEqual(secret["view"], "json")
        self.assertEqual(secret["value"]["seeded"], [MASK])
        self.assertEqual(secret["value"]["entries"]["gh_token"]["value"], MASK)
        self.assertNotIn("ghp_", json.dumps(secret))
        settings = cell_detail(self.database, "singletons", settings_rowid, "data_json")
        self.assertEqual(settings["value"]["entries"]["timezone"]["value"], "UTC")

    def test_pages_are_newest_first_and_the_cursor_ends_at_the_last_row(self):
        self._write_many(
            "INSERT INTO launches VALUES (?, ?, ?, ?)",
            [(f"r{index}", "done", "2026-12-21", json.dumps({"n": index})) for index in range(120)],
        )
        first = table_page(self.database, "launches")
        self.assertEqual(first["row_count"], 120)
        self.assertEqual(len(first["rows"]), ROW_LIMIT)
        self.assertEqual(first["rows"][0]["rowid"], 120)
        self.assertEqual(first["next_offset"], ROW_LIMIT)
        last = table_page(self.database, "launches", offset=100)
        self.assertEqual(len(last["rows"]), 20)
        self.assertIsNone(last["next_offset"])
        self.assertEqual(table_page(self.database, "launches", offset=500)["rows"], [])
        self.assertEqual(len(table_page(self.database, "launches", limit=5)["rows"]), 5)

    def test_a_page_stops_at_the_response_budget_and_the_cursor_resumes_without_gaps(self):
        self._write_many(
            "INSERT INTO launches VALUES (?, ?, ?, ?)",
            [(f"r{index}", "done", "2026-12-21", json.dumps({"n": index, "text": "x" * 500})) for index in range(40)],
        )
        seen: list[int] = []
        pages = 0
        offset: int | None = 0
        with patch.object(_browse, "RESPONSE_BYTES", 20 * 1024):
            while offset is not None:
                page = table_page(self.database, "launches", offset=offset)
                self.assertLessEqual(len(page["rows"]), ROW_LIMIT)
                seen.extend(row["rowid"] for row in page["rows"])
                offset = page["next_offset"]
                pages += 1
        self.assertEqual(seen, list(range(40, 0, -1)))
        self.assertGreater(pages, 1)

    def test_a_large_text_value_is_read_in_windows_that_reassemble_exactly_and_stay_masked(self):
        secret = "ghp_abcdefghijklmnopqrstuvwxyz0123"
        value = "é" * 50_000 + secret + "z" * 10
        rowid = self._write("INSERT INTO launches VALUES (?, ?, ?, ?)", ("big", "done", "2026-12-21", value))
        parts: list[str] = []
        windows: list[dict] = []
        offset: int | None = 0
        while offset is not None:
            detail = cell_detail(self.database, "launches", rowid, "data_json", offset=offset)
            self.assertEqual(detail["view"], "text")
            windows.append(detail)
            parts.append(detail["text"])
            offset = detail["next_offset"]
        assembled = "".join(parts)
        self.assertGreater(len(windows), 1)
        self.assertEqual(assembled, mask_text(value))
        self.assertNotIn(secret, assembled)

    def test_a_blob_shows_only_its_size_and_a_null_shows_null(self):
        self._write(
            "INSERT INTO factory_project_records VALUES (?, ?, ?)", ("raw/a.md", b"ghp_secret body", "sha-1")
        )
        self._write("INSERT INTO sign_ins VALUES (?, ?, ?, ?, ?, ?)", ("s2", "Unsigned", "{}", None, None, None))
        page = table_page(self.database, "factory_project_records")
        cells = dict(zip((column["name"] for column in page["columns"]), page["rows"][0]["cells"]))
        self.assertEqual(cells["content"], {"kind": "blob", "bytes": len(b"ghp_secret body")})
        self.assertNotIn("ghp_", json.dumps(page))
        signed = table_page(self.database, "sign_ins")
        login_cell = dict(zip((column["name"] for column in signed["columns"]), signed["rows"][0]["cells"]))["login"]
        self.assertEqual(login_cell, {"kind": "null"})

    def test_unknown_tables_columns_and_rows_are_refused(self):
        self._seed_sign_in()
        with self.assertRaises(UnknownTable):
            table_page(self.database, "sqlite_master")
        with self.assertRaises(UnknownTable):
            table_page(self.database, "without_rowid_table")
        with self.assertRaises(UnknownTable):
            cell_detail(self.database, "missing_table", 1, "name")
        with self.assertRaises(UnknownColumn):
            cell_detail(self.database, "sign_ins", 1, "missing_column")
        with self.assertRaises(UnknownRow):
            cell_detail(self.database, "sign_ins", 999, "name")

    def test_the_browse_connection_refuses_writes(self):
        self._seed_sign_in()
        with self.database.read() as conn:
            _browse._read_only(conn)
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM sign_ins")
        self.assertEqual(table_page(self.database, "sign_ins")["row_count"], 1)


if __name__ == "__main__":
    unittest.main()
