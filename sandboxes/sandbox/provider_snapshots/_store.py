"""SQLite persistence for scope-scoped provider snapshots."""

from __future__ import annotations

import json
from typing import Any

from sandbox.factory_db import FactoryDatabase

_SCHEMA = """
CREATE TABLE IF NOT EXISTS provider_snapshots (
    dataset TEXT NOT NULL,
    scope TEXT NOT NULL,
    payload TEXT,
    refreshed_at TEXT,
    attempted_at TEXT,
    error TEXT,
    PRIMARY KEY (dataset, scope)
);
"""


def _clean(value: str, *, label: str) -> str:
    clean = (value or "").strip()
    if not clean or len(clean) > 300 or any(character in clean for character in ("\n", "\r", "\0")):
        raise ValueError(f"Invalid provider snapshot {label}.")
    return clean


class ProviderSnapshotStore:
    """One row per dataset and exact account/team/repository/query scope."""

    def __init__(self, path: str | FactoryDatabase):
        self.database = FactoryDatabase.coerce(path)
        self.database.register_schema("provider_snapshots", _SCHEMA)

    def read(self, dataset: str, scope: str) -> dict[str, Any] | None:
        dataset = _clean(dataset, label="dataset")
        scope = _clean(scope, label="scope")
        with self.database.read() as db:
            row = db.execute(
                "SELECT payload, refreshed_at, attempted_at, error FROM provider_snapshots "
                "WHERE dataset = ? AND scope = ?",
                (dataset, scope),
            ).fetchone()
        if row is None:
            return None
        payload: Any = None
        if row["payload"]:
            try:
                payload = json.loads(row["payload"])
            except ValueError:
                payload = None
        return {
            "dataset": dataset,
            "scope": scope,
            "payload": payload,
            "refreshed_at": row["refreshed_at"],
            "attempted_at": row["attempted_at"],
            "error": row["error"],
        }

    def save_success(self, dataset: str, scope: str, payload: dict, refreshed_at: str) -> dict[str, Any]:
        dataset = _clean(dataset, label="dataset")
        scope = _clean(scope, label="scope")
        with self.database.transaction() as db:
            db.execute(
                "INSERT INTO provider_snapshots (dataset, scope, payload, refreshed_at, attempted_at, error) "
                "VALUES (?, ?, ?, ?, ?, NULL) "
                "ON CONFLICT(dataset, scope) DO UPDATE SET payload = excluded.payload, "
                "refreshed_at = excluded.refreshed_at, attempted_at = excluded.attempted_at, error = NULL",
                (dataset, scope, json.dumps(payload, sort_keys=True), refreshed_at, refreshed_at),
            )
        return self.read(dataset, scope) or {}

    def update_payload(self, dataset: str, scope: str, payload: dict) -> dict[str, Any] | None:
        """Replace only the payload JSON of an existing row, preserving its timestamps and error."""
        dataset = _clean(dataset, label="dataset")
        scope = _clean(scope, label="scope")
        with self.database.transaction() as db:
            existing = db.execute(
                "SELECT 1 FROM provider_snapshots WHERE dataset = ? AND scope = ?",
                (dataset, scope),
            ).fetchone()
            if existing is None:
                return None
            db.execute(
                "UPDATE provider_snapshots SET payload = ? WHERE dataset = ? AND scope = ?",
                (json.dumps(payload, sort_keys=True), dataset, scope),
            )
        return self.read(dataset, scope)

    def save_failure(self, dataset: str, scope: str, error: str, attempted_at: str) -> dict[str, Any]:
        dataset = _clean(dataset, label="dataset")
        scope = _clean(scope, label="scope")
        message = (error or "Provider refresh failed.").strip()[:500]
        with self.database.transaction() as db:
            db.execute(
                "INSERT INTO provider_snapshots (dataset, scope, payload, refreshed_at, attempted_at, error) "
                "VALUES (?, ?, NULL, NULL, ?, ?) "
                "ON CONFLICT(dataset, scope) DO UPDATE SET attempted_at = excluded.attempted_at, "
                "error = excluded.error",
                (dataset, scope, attempted_at, message),
            )
        return self.read(dataset, scope) or {}
