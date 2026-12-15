"""Importing the logins saved on the slot Volumes: one Sign-in per distinct identity. Names and counts only come back."""

from __future__ import annotations

from typing import Any

from . import _schema
from ._identity import identity_from_files
from ._layout import EXCLUSIVE, SLOTS, layout_for, slot_prefixes, volume_name
from ._staging import legacy_claim_busy, read_back

_REFUSED = (ValueError, RuntimeError, KeyError)


def import_logins(service: Any) -> dict[str, Any]:
    """Read every configured Modal Profile's free slot Volumes once and store each distinct saved login."""
    report: dict[str, list[dict[str, str]]] = {"imported": [], "already_present": [], "skipped": []}
    prefixes = slot_prefixes()
    seen: set[tuple[str, str]] = set()
    for profile in service.modal.configured_profiles():
        _, environment, client = service.modal.scope(profile)
        for provider in EXCLUSIVE:
            if not prefixes.get(provider):
                continue
            for slot in SLOTS:
                name = volume_name(prefixes[provider], slot)
                if (environment, name) in seen:
                    continue
                seen.add((environment, name))
                _import_slot(service, report, provider, slot, name, environment, client)
    return {**report, "counts": {key: len(value) for key, value in report.items()}}


def _import_slot(service: Any, report: dict, provider: str, slot: str, name: str, environment: str, client: Any) -> None:
    layout = layout_for(provider)
    item = {"provider": provider, "volume": name}
    try:
        volume = service.modal.volume(name, client=client, environment=environment, create=False)
        with service.database.read() as conn:
            occupied = slot in _schema.occupied_slots(conn, environment, provider)
        if occupied or legacy_claim_busy(volume, layout, service.modal, client=client, environment=environment):
            report["skipped"].append({**item, "reason": "in_use"})
            return
        files = read_back(volume, layout)
    except Exception:  # noqa: BLE001 - an empty or unreadable slot is reported by name, never guessed at
        report["skipped"].append({**item, "reason": "no_saved_login"})
        return
    identity = identity_from_files(provider, files)
    if identity is None:
        report["skipped"].append({**item, "reason": "no_identity"})
        return
    existing = {view.get("identity") for view in service.signs.accounts(provider)}
    if identity in existing:
        report["already_present"].append({**item, "account": identity})
        return
    card = None
    try:
        card = service.signs.create_account(provider, identity)
        service.signs.set_credentials(card["sign_ins"][0]["id"], files, identity=identity)
    except _REFUSED:
        _discard(service, card)
        report["skipped"].append({**item, "reason": "refused"})
        return
    report["imported"].append({**item, "account": identity})


def _discard(service: Any, card: dict | None) -> None:
    if card is None:
        return
    try:
        service.signs.remove_account(card["id"])
    except _REFUSED:
        return
