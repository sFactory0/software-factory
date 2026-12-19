"""Verified credential writes: blob validation, the identity rules, publish and direct set.

A write is accepted only for a Sign-in whose blobs match its Provider, and only when the identity rules hold:
a card is one external account, so a login for another account, or for an account already on another card
of the same Provider, is refused and the stored credentials stay as they were. An exclusive card's Sign-in becomes
ready only once the card has its identity, so a write that confirms none is refused too.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from typing import Any

from sandbox.providers import sharing_of, sign_in_blob_names

from . import _logins, _selection, _store

MAX_BLOB_BYTES = 100_000
UNCONFIRMED = "The login did not confirm this account's identity"
CLAUDE_CONFIG = ".claude.json"
# Claude Code writes these runtime caches into its config; they are not account settings and can grow past the limit.
CLAUDE_RUNTIME_CACHES = (
    "additionalModelCostsCache",
    "cachedExperimentData",
    "cachedFeatureFlags",
    "cachedGrowthBookFeatures",
    "cachedUsageUtilization",
)


def encode(blobs: Mapping[str, str]) -> str:
    return json.dumps(dict(sorted(blobs.items())))


def decode(raw: str | None) -> dict[str, bytes]:
    """The blobs of a stored Sign-in as bytes, the form a lease hands to its consumer."""
    return {name: text.encode("utf-8") for name, text in json.loads(raw or "{}").items()}


def validate(provider: str, files: Any) -> dict[str, str]:
    """Check the blob names, types, size and encoding; return the UTF-8 text to store.

    Claude's runtime cache fields are dropped from its config before the size check, so they cannot make a valid
    save-back exceed the limit. A config without those fields, or not shaped as a JSON object, is left byte-for-byte.
    """
    if not isinstance(files, Mapping):
        raise ValueError("Credential files must map each blob name to bytes")
    expected = set(sign_in_blob_names(provider))
    if set(files) != expected:
        raise ValueError("Credential files do not match provider")
    checked: dict[str, str] = {}
    for name in sorted(expected):
        value = files[name]
        if not isinstance(value, (bytes, bytearray)):
            raise ValueError("Credential files must be bytes")
        if provider == "claude" and name == CLAUDE_CONFIG:
            value = _without_claude_runtime_caches(value)
        if len(value) > MAX_BLOB_BYTES:
            raise ValueError(f"Credential file {name} is larger than {MAX_BLOB_BYTES} bytes")
        try:
            checked[name] = bytes(value).decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("Credential files must be UTF-8 text") from None
    return checked


def _without_claude_runtime_caches(value: bytes | bytearray) -> bytes:
    raw = bytes(value)
    try:
        config = json.loads(raw.decode("utf-8"))
    except ValueError:
        return raw
    if not isinstance(config, dict) or not any(key in config for key in CLAUDE_RUNTIME_CACHES):
        return raw
    for key in CLAUDE_RUNTIME_CACHES:
        config.pop(key, None)
    return json.dumps(config, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def check_identity(conn: sqlite3.Connection, account: sqlite3.Row, identity: str | None) -> None:
    """Refuse a login whose account is not this card's, or is already another card's. An exclusive card needs one.

    A shared card's Sign-in may be ready without an identity; an exclusive card's may not (ADR 0214, decision 10).
    """
    if identity is None:
        if account["identity"] is not None or sharing_of(account["provider"]) == "exclusive":
            raise RuntimeError(UNCONFIRMED)
        return
    if account["identity"] is None:
        if _store.identity_owner(conn, account["provider"], identity, account["id"]) is not None:
            raise RuntimeError("This Provider account is already added")
        return
    if account["identity"] != identity:
        raise RuntimeError("This login is for a different account than this card")


def _fetch(conn: sqlite3.Connection, sign_in_id: str) -> sqlite3.Row:
    row = _store.sign_in(conn, sign_in_id)
    if row is None:
        raise KeyError(sign_in_id)
    return row


def publish(conn: sqlite3.Connection, now: float, sign_in_id: str, attempt_id: str, files: Any,
            identity: str | None, identity_label: str | None) -> dict[str, Any]:
    """Store the verified credentials of a live login attempt and end the attempt as a success."""
    row = _fetch(conn, sign_in_id)
    _, attempt = _logins.active_attempt(conn, now, sign_in_id, attempt_id)
    if row["removal_pending"]:
        raise RuntimeError("Sign-in is being removed")
    blobs = validate(row["provider"], files)
    account = _store.account(conn, row["account_id"])
    check_identity(conn, account, identity)
    done = _logins.succeed(attempt)
    _store.set_sign_in(conn, sign_in_id, credentials=encode(blobs), state="ready", version=row["version"] + 1,
                       login=json.dumps(done), login_secret=None, login_until=None)
    if identity is not None:
        _store.set_account(conn, account["id"], identity=identity, identity_label=identity_label)
    return done


def set_credentials(conn: sqlite3.Connection, now: float, sign_in_id: str, files: Any,
                    identity: str | None, account_hint: str | None) -> str:
    """Write credentials directly (OpenCode key, Antigravity import, env seeding). Returns the card id."""
    row = _fetch(conn, sign_in_id)
    if row["removal_pending"]:
        raise RuntimeError("Sign-in is being removed")
    if _selection.login_active(row, now):
        raise RuntimeError("Sign-in login is in progress")
    if _store.lease_count(conn, sign_in_id):
        raise RuntimeError("Sign-in is currently in use")
    blobs = validate(row["provider"], files)
    account = _store.account(conn, row["account_id"])
    check_identity(conn, account, identity)
    fields: dict[str, Any] = {"credentials": encode(blobs), "state": "ready", "version": row["version"] + 1}
    if account_hint is not None:
        fields["account_hint"] = account_hint
    _store.set_sign_in(conn, sign_in_id, **fields)
    if identity is not None:
        # A direct write has no separate label, so the identity text is its own label.
        _store.set_account(conn, account["id"], identity=identity, identity_label=identity)
    return account["id"]


def mark_required(conn: sqlite3.Connection, sign_in_id: str) -> str:
    """A revoked refresh credential: keep the name and the blobs, and ask for a new sign-in."""
    row = _fetch(conn, sign_in_id)
    if row["state"] in ("ready", "sign_in_required"):
        _store.set_sign_in(conn, sign_in_id, state="sign_in_required")
    return row["account_id"]
