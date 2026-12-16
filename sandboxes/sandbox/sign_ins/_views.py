"""Public views of Provider accounts, Sign-ins, login attempts, leases and eligibility.

Nothing built here carries a credential blob, a login secret or key text. A key shows only its last four
characters, and only when the key is long enough that those four do not reveal most of it.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Mapping, Sequence

from sandbox.providers import PROVIDERS, sharing_of

from . import _logins, _selection, _store

KEY_HINT_MIN_LENGTH = 12
_DETAIL = {
    "unsigned": "Not signed in",
    "ready": "Ready",
    "sign_in_required": "Sign-in required",
    "unknown": "Unknown (held until recovered)",
}


def key_hint(key: str) -> str | None:
    text = key.strip()
    return text[-4:] if len(text) >= KEY_HINT_MIN_LENGTH else None


def providers() -> list[dict[str, str]]:
    return [{"id": row.id, "title": row.title, "sharing": row.sharing} for row in PROVIDERS]


def public_attempt(raw: str | None) -> dict[str, Any] | None:
    return json.loads(raw) if raw else None


def lease_view(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "kind": row["consumer_kind"], "label": row["consumer_label"], "state": row["state"],
        "since": row["created"], "reason": row["hold_reason"],
    }


def _detail(row: sqlite3.Row, now: float) -> str:
    attempt = public_attempt(row["login"])
    if attempt and attempt.get("status") in _logins.ACTIVE and _selection.login_active(row, now):
        return attempt.get("detail") or "Signing in"
    return _DETAIL.get(row["state"], row["state"])


def sign_in_view(row: sqlite3.Row, leases: Sequence[sqlite3.Row], now: float) -> dict[str, Any]:
    code = _selection.reason(row, leases, now)
    return {
        "id": row["id"], "name": row["name"], "state": row["state"], "detail": _detail(row, now),
        "eligible": code == _selection.ELIGIBLE, "reason": code,
        "removal_pending": bool(row["removal_pending"]), "account_hint": row["account_hint"],
        "login": public_attempt(row["login"]),
        "leases": [lease_view(lease) for lease in leases],
    }


def _lease_map(conn: sqlite3.Connection, provider: str | None) -> dict[str, list[sqlite3.Row]]:
    return _store.leases_by_sign_in(conn, provider)


def _primary_ids(cards: Sequence[sqlite3.Row]) -> set[str]:
    """The first card of each Provider in automatic order that is not being removed."""
    primary: set[str] = set()
    seen: set[str] = set()
    for card in cards:
        if card["removal_pending"] or card["provider"] in seen:
            continue
        seen.add(card["provider"])
        primary.add(card["id"])
    return primary


def _account_view(card: sqlite3.Row, sign_in_rows: Sequence[sqlite3.Row], lease_map: Mapping[str, Any],
                  now: float, primary: bool) -> dict[str, Any]:
    return {
        "id": card["id"], "provider": card["provider"], "name": card["name"],
        "identity": card["identity"], "identity_label": card["identity_label"],
        "primary": primary, "removal_pending": bool(card["removal_pending"]),
        "sharing": sharing_of(card["provider"]),
        "sign_ins": [sign_in_view(row, lease_map.get(row["id"], []), now) for row in sign_in_rows],
    }


def accounts(conn: sqlite3.Connection, provider: str | None, now: float) -> list[dict[str, Any]]:
    cards = _store.accounts(conn, provider)
    primary = _primary_ids(cards)
    lease_map = _lease_map(conn, provider)
    return [
        _account_view(card, _store.sign_ins_of_account(conn, card["id"]), lease_map, now, card["id"] in primary)
        for card in cards
    ]


def account(conn: sqlite3.Connection, account_id: str, now: float) -> dict[str, Any]:
    card = _store.account(conn, account_id)
    if card is None:
        raise KeyError(account_id)
    cards = _store.accounts(conn, card["provider"])
    return _account_view(card, _store.sign_ins_of_account(conn, account_id), _lease_map(conn, card["provider"]),
                         now, account_id in _primary_ids(cards))


def account_or_snapshot(conn: sqlite3.Connection, account_id: str, now: float,
                        snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """The live view, or, once the card is deleted, its last view with removal pending and no Sign-ins."""
    if _store.account(conn, account_id) is None:
        return {**snapshot, "removal_pending": True, "sign_ins": []}
    return account(conn, account_id, now)


def eligibility(conn: sqlite3.Connection, provider: str, now: float) -> list[dict[str, Any]]:
    """One row per Sign-in, accounts in account order. ``account_reason`` is the account's own reason."""
    lease_map = _lease_map(conn, provider)
    rows = _store.ordered_sign_ins(conn, provider)
    codes = [_selection.reason(row, lease_map.get(row["id"], []), now) for row in rows]
    account_codes: dict[str, list[str]] = {}
    for row, code in zip(rows, codes):
        account_codes.setdefault(row["account_id"], []).append(code)
    return [
        {
            "id": row["id"], "account_id": row["account_id"], "name": row["name"],
            "eligible": code == _selection.ELIGIBLE, "reason": code, "state": row["state"],
            "account_name": row["account_name"], "account_reason": _account_reason(account_codes[row["account_id"]]),
        }
        for row, code in zip(rows, codes)
    ]


def _account_reason(codes: Sequence[str]) -> str:
    """An account is eligible when any of its Sign-ins is; otherwise its reason is the aggregate of their reasons."""
    return _selection.ELIGIBLE if _selection.ELIGIBLE in codes else _selection.aggregate(codes)


def sign_in_context(conn: sqlite3.Connection, sign_in_id: str) -> dict[str, Any]:
    """What a login flow needs to know about a Sign-in. It holds no credential."""
    row = _store.sign_in(conn, sign_in_id)
    if row is None:
        raise KeyError(sign_in_id)
    card = _store.account(conn, row["account_id"])
    return {
        "id": row["id"], "account_id": row["account_id"], "account_name": card["name"],
        "provider": row["provider"], "sharing": row["sharing"], "name": row["name"], "state": row["state"],
        "identity": card["identity"], "identity_label": card["identity_label"],
        "removal_pending": bool(row["removal_pending"]), "account_hint": row["account_hint"],
    }
