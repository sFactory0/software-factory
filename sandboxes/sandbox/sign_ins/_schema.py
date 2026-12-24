"""The unified schema, the one-time import of the legacy Sign-in rows, and environment seeding.

The legacy tables are read only: ``host_signins`` (Codex and Claude reservations) and the
``singletons`` rows ``antigravity_accounts`` and ``opencode_sign_in``. They stay in place for one release.
"""

from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
import time
import uuid
from typing import Any, Callable, Mapping

from sandbox.factory_db import FactoryDatabase
from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET

from . import _store
from ._cards import SHARED_SIGN_IN_NAME
from ._views import key_hint

logger = logging.getLogger(__name__)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS provider_accounts (
    id TEXT PRIMARY KEY, provider TEXT NOT NULL, name TEXT NOT NULL,
    identity TEXT, identity_label TEXT,
    primary_rank REAL NOT NULL DEFAULT 0,
    removal_pending INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS provider_accounts_identity
    ON provider_accounts(provider, identity) WHERE identity IS NOT NULL;

CREATE TABLE IF NOT EXISTS sign_ins (
    id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES provider_accounts(id),
    provider TEXT NOT NULL, name TEXT NOT NULL, sharing TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'unsigned',
    credentials TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 0,
    account_hint TEXT,
    removal_pending INTEGER NOT NULL DEFAULT 0,
    quota_key TEXT, instance_id TEXT,
    login TEXT, login_secret TEXT, login_until REAL,
    sequence INTEGER NOT NULL, created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS sign_ins_account ON sign_ins(account_id);

CREATE TABLE IF NOT EXISTS sign_in_leases (
    token TEXT PRIMARY KEY, sign_in_id TEXT NOT NULL REFERENCES sign_ins(id),
    provider TEXT NOT NULL, sharing TEXT NOT NULL,
    consumer_kind TEXT NOT NULL, consumer_label TEXT NOT NULL,
    external_ref TEXT,
    state TEXT NOT NULL DEFAULT 'active',
    until REAL, saved_version INTEGER, hold_reason TEXT,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS sign_in_leases_sign_in ON sign_in_leases(sign_in_id);
CREATE INDEX IF NOT EXISTS sign_in_leases_consumer ON sign_in_leases(provider, consumer_kind);
CREATE UNIQUE INDEX IF NOT EXISTS sign_in_leases_one_exclusive
    ON sign_in_leases(sign_in_id) WHERE sharing = 'exclusive';

CREATE TABLE IF NOT EXISTS sign_in_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

SCHEMA_NAME = "sign_ins"
MIGRATION_KEY = "migration"
MIGRATION_VALUE = "unified-v1"
RETIRED_ANTIGRAVITY_IDS = "antigravity_retired_instance_ids"
SEEDED_PROVIDERS = ("antigravity", "opencode")
EXPIRED_DETAIL = "Login expired. Start a new login."
ANTIGRAVITY_SINGLETON = "antigravity_accounts"
OPENCODE_SINGLETON = "opencode_sign_in"
_ANTIGRAVITY_FIELDS = ("access_token", "refresh_token", "expires_at", "client_id", "client_secret")
_TERMINAL_LEGACY = {
    "ready": "success", "success": "success", "failed": "failed", "error": "failed",
    "cancelled": "cancelled", "expired": "expired",
}


# Migration --------------------------------------------------------------------------------------

def migrate_legacy(conn: sqlite3.Connection) -> None:
    """Import the legacy rows once. ``register_schema`` calls this after the DDL script, inside its transaction.

    It opens its own transaction only when a caller invokes it directly outside one.
    """
    owns = not conn.in_transaction
    if owns:
        conn.execute("BEGIN IMMEDIATE")
    try:
        if _store.setting(conn, MIGRATION_KEY) != MIGRATION_VALUE:
            now = time.time()
            _import_host_signins(conn, now)
            _import_antigravity(conn, now)
            _import_opencode(conn, now)
            _store.put_setting(conn, MIGRATION_KEY, MIGRATION_VALUE)
            logger.info("Sign-in store: imported legacy Sign-in rows (%s)", MIGRATION_VALUE)
    except BaseException:
        if owns:
            conn.execute("ROLLBACK")
        raise
    if owns:
        conn.execute("COMMIT")


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _singleton(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    if not _table_exists(conn, "singletons"):
        return None
    row = conn.execute("SELECT data_json FROM singletons WHERE name=?", (name,)).fetchone()
    return json.loads(row[0]) if row else None


def _column(row: sqlite3.Row, name: str) -> Any:
    """Read a column an older release may not have created."""
    return row[name] if name in row.keys() else None


def _legacy_login(attempt: dict[str, Any] | None) -> str | None:
    """A finished legacy attempt keeps its public view. An unfinished one was owned by the old process and expires."""
    if not attempt:
        return None
    status = _TERMINAL_LEGACY.get(attempt.get("status"), "expired")
    detail = EXPIRED_DETAIL if status == "expired" else (attempt.get("detail") or attempt.get("error") or "")
    return json.dumps({"id": attempt.get("id") or uuid.uuid4().hex, "status": status, "detail": detail,
                       "expires_at": attempt.get("expires_at")})


def _import_host_signins(conn: sqlite3.Connection, now: float) -> None:
    """Codex and Claude rows: one card per (Provider, account), one card per account-less row."""
    if not _table_exists(conn, "host_signins"):
        return
    rows = conn.execute("SELECT * FROM host_signins ORDER BY created, rowid").fetchall()
    groups: dict[tuple, list[sqlite3.Row]] = {}
    for row in rows:
        key = (row["provider"], row["account"]) if row["account"] else (row["provider"], None, row["id"])
        groups.setdefault(key, []).append(row)
    ranks: dict[str, int] = {}
    for members in groups.values():
        first = members[0]
        provider, identity = first["provider"], first["account"]
        account_id = uuid.uuid4().hex
        rank = ranks.get(provider, 0)
        ranks[provider] = rank + 1
        _store.put_account(conn, {
            "id": account_id, "provider": provider, "name": identity or first["name"],
            "identity": identity, "identity_label": identity, "primary_rank": float(rank),
            "removal_pending": 0, "created": first["created"],
        })
        for sequence, row in enumerate(members, start=1):
            lease = _legacy_lease(row, provider, now)
            state = "unknown" if lease and lease["state"] == "held" else ("ready" if row["ready"] else "unsigned")
            _store.put_sign_in(conn, {
                "id": row["id"], "account_id": account_id, "provider": provider, "name": row["name"],
                "sharing": "exclusive", "state": state, "credentials": row["credentials"] or "{}",
                "version": 0, "account_hint": None, "removal_pending": 0, "quota_key": None, "instance_id": None,
                "login": _legacy_login(json.loads(row["attempt"]) if row["attempt"] else None),
                "login_secret": None, "login_until": None, "sequence": sequence, "created": row["created"],
            })
            if lease:
                lease["sign_in_id"] = row["id"]
                _store.put_lease(conn, lease)
        _store.put_setting(conn, f"sequence:{account_id}", str(len(members)))


def _legacy_lease(row: sqlite3.Row, provider: str, now: float) -> dict[str, Any] | None:
    """An active reservation keeps its expiry. An expired or inf-held one (a failed stop) is held until recovered."""
    token = _column(row, "reservation")
    if not token or token.startswith("login:"):
        return None
    until = _column(row, "reservation_until")
    held = until is None or math.isinf(until) or until <= now
    return {
        "token": token, "provider": provider, "sharing": "exclusive",
        "consumer_kind": _store.LEGACY_CONSUMER_KIND,
        "consumer_label": _column(row, "reservation_owner") or "Legacy reservation",
        "external_ref": None, "state": "held" if held else "active", "until": None if held else until,
        "saved_version": None, "hold_reason": "Reservation expired before the upgrade" if held else None,
        "created": now,
    }


def _import_antigravity(conn: sqlite3.Connection, now: float) -> None:
    state = _singleton(conn, ANTIGRAVITY_SINGLETON)
    if state is None:
        return
    _store.put_setting(conn, "seeded:antigravity", "1")
    subjects: set[str] = set()
    for rank, account in enumerate(state.get("accounts", [])):
        credentials = account.get("credentials")
        subject = account.get("subject")
        identity = subject if subject and subject not in subjects else None
        if identity:
            subjects.add(identity)
        if credentials:
            blob = {name: credentials.get(name, 0 if name == "expires_at" else "") for name in _ANTIGRAVITY_FIELDS}
            stored = json.dumps({"credentials.json": json.dumps(blob)})
            status = "sign_in_required" if account.get("sign_in_required") else "ready"
        else:
            stored, status = "{}", "unsigned"
        _put_shared_card(
            conn, now, provider="antigravity", name=account.get("name") or "Account", rank=rank,
            state=status, credentials=stored, identity=identity, identity_label=account.get("email"),
            sign_in_id=account.get("id"), version=int(account.get("version") or 0),
            quota_key=account.get("quota_key"), instance_id=account.get("instance_id"),
            login=_legacy_login(account.get("attempt")),
        )
    retired = [str(item) for item in state.get("used_instances", [])]
    _store.put_setting(conn, RETIRED_ANTIGRAVITY_IDS, json.dumps(list(dict.fromkeys(retired))))


def _import_opencode(conn: sqlite3.Connection, now: float) -> None:
    state = _singleton(conn, OPENCODE_SINGLETON)
    if state is None:
        return
    _store.put_setting(conn, "seeded:opencode", "1")
    sign_in = state.get("sign_in")
    if not sign_in or not sign_in.get("key"):
        return
    key = sign_in["key"]
    _put_shared_card(
        conn, now, provider="opencode", name="OpenCode", rank=0,
        state="sign_in_required" if sign_in.get("status") == "sign_in_required" else "ready",
        credentials=json.dumps({"key": key}), account_hint=key_hint(key),
    )


def _put_shared_card(conn: sqlite3.Connection, now: float, *, provider: str, name: str, rank: int, state: str,
                     credentials: str, identity: str | None = None, identity_label: str | None = None,
                     sign_in_id: str | None = None, version: int = 0, account_hint: str | None = None,
                     quota_key: str | None = None, instance_id: str | None = None,
                     login: str | None = None) -> str:
    """One card holding one Shared Sign-in, written in the unified shape."""
    account_id = uuid.uuid4().hex
    _store.put_account(conn, {
        "id": account_id, "provider": provider, "name": name, "identity": identity,
        "identity_label": identity_label, "primary_rank": float(rank), "removal_pending": 0, "created": now,
    })
    _store.put_sign_in(conn, {
        "id": sign_in_id or uuid.uuid4().hex, "account_id": account_id, "provider": provider,
        "name": SHARED_SIGN_IN_NAME, "sharing": "shared", "state": state, "credentials": credentials,
        "version": version, "account_hint": account_hint, "removal_pending": 0, "quota_key": quota_key,
        "instance_id": instance_id, "login": login, "login_secret": None, "login_until": None,
        "sequence": 1, "created": now,
    })
    _store.put_setting(conn, f"sequence:{account_id}", "1")
    return account_id


# Environment seeding ----------------------------------------------------------------------------

def seed_from_environment(database: FactoryDatabase, environ: Mapping[str, str], clock: Callable[[], float]) -> None:
    """Seed ANTIGRAVITY_TOKENS and OPENCODE_GO_API_KEY once per Provider, and only into a Provider with no card."""
    with database.read() as conn:
        if all(_store.setting(conn, f"seeded:{provider}") is not None for provider in SEEDED_PROVIDERS):
            return
    with database.transaction() as conn:
        now = clock()
        for provider in SEEDED_PROVIDERS:
            if _store.setting(conn, f"seeded:{provider}") is not None:
                continue
            if not _store.accounts(conn, provider):
                if provider == "antigravity":
                    _seed_antigravity(conn, now, environ.get("ANTIGRAVITY_TOKENS", "[]"))
                else:
                    _seed_opencode(conn, now, environ.get("OPENCODE_GO_API_KEY", ""))
            _store.put_setting(conn, f"seeded:{provider}", "1")


def _seed_antigravity(conn: sqlite3.Connection, now: float, raw: str) -> None:
    entries = _antigravity_entries(raw)
    for rank, (name, token, instance) in enumerate(entries):
        blob = json.dumps({
            "access_token": "", "refresh_token": token, "expires_at": 0,
            "client_id": ANTIGRAVITY_CLIENT_ID, "client_secret": ANTIGRAVITY_CLIENT_SECRET,
        })
        _put_shared_card(conn, now, provider="antigravity", name=name, rank=rank, state="ready",
                         credentials=json.dumps({"credentials.json": blob}), quota_key=name, instance_id=instance)
    if entries:
        existing = json.loads(_store.setting(conn, RETIRED_ANTIGRAVITY_IDS) or "[]")
        merged = existing + [instance for _, _, instance in entries if instance not in existing]
        _store.put_setting(conn, RETIRED_ANTIGRAVITY_IDS, json.dumps(merged))


def _antigravity_entries(raw: str) -> list[tuple[str, str, str]]:
    """(name, refresh token, instance id) per account. The first keeps the "antigravity" instance id."""
    try:
        entries = json.loads(raw or "[]")
        if not isinstance(entries, list):
            raise ValueError
        result: list[tuple[str, str, str]] = []
        names: set[str] = set()
        instances: set[str] = set()
        for index, entry in enumerate(entries):
            if isinstance(entry, str):
                name, token = f"Account {index + 1}", entry
            elif isinstance(entry, dict):
                name = entry.get("name") or f"Account {index + 1}"
                token = entry.get("token") or entry.get("refresh_token")
            else:
                raise ValueError
            if not isinstance(name, str) or not isinstance(token, str) or not token:
                raise ValueError
            instance = "antigravity" if index == 0 else f"antigravity-{_slug(name)}"
            if instance in instances or name in names:
                raise ValueError
            names.add(name)
            instances.add(instance)
            result.append((name, token, instance))
        return result
    except (ValueError, TypeError):
        raise ValueError(
            "Cannot import ANTIGRAVITY_TOKENS: expected uniquely named accounts with distinct provider IDs "
            "and refresh tokens."
        ) from None


def _slug(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "-", name.lower().strip()).strip("-") or "account"


def _seed_opencode(conn: sqlite3.Connection, now: float, raw: str) -> None:
    key = (raw or "").strip()
    if key:
        _put_shared_card(conn, now, provider="opencode", name="OpenCode", rank=0, state="ready",
                         credentials=json.dumps({"key": key}), account_hint=key_hint(key))
