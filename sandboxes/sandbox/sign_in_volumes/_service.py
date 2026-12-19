"""The working-copy service: one lock and one Modal seam over the Sign-in store, and the entry points the rest calls.

Claims, settlements and imports run under one process lock, so a slot's blobs are never wiped under a new claim on
the same slot. The database is the store's own FactoryDatabase, so a claim's slot and its lease share a transaction.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from sandbox.factory_db import FactoryDatabase
from sandbox.sign_ins import SignIns, sign_ins, validate_selections

from . import _claim, _import, _schema, _settle
from ._claim import ClaimPlan, ClaimSet
from ._layout import EXCLUSIVE, layout_for, slot_prefixes, volume_name
from ._modal import ModalAdapter

logger = logging.getLogger(__name__)
_LOCK = threading.RLock()


class WorkingCopies:
    def __init__(self, signs: SignIns, modal: ModalAdapter | None = None) -> None:
        self.signs = signs
        self.database: FactoryDatabase = signs.database
        self.modal = modal or ModalAdapter()
        self.database.register_schema(_schema.SCHEMA_NAME, _schema.SCHEMA_SQL)

    def now(self) -> float:
        return self.signs.now()

    def claim(self, plan: ClaimPlan) -> ClaimSet:
        """Settle what has stopped first, so a slot a finished sandbox still holds is free for this launch."""
        with _LOCK:
            _settle.reconcile(self)
            return _claim.claim(self, plan)

    def claim_for_cli(self, body: dict[str, Any]) -> dict[str, Any]:
        """A CLI launch's exclusive claims: one entry per lease, primary first, with its slot, lease token and Volume
        identity. Blobs are staged here, never sent. A Provider with no lease gets one entry, with its reason."""
        plan = ClaimPlan(
            modal_profile=body.get("modal_profile"), sandbox_name=body["sandbox_name"], sandbox_app=body["app_name"],
            providers=EXCLUSIVE, selections=validate_selections(body.get("sign_ins")), prefixes=slot_prefixes(),
        )
        claim_set = self.claim(plan)
        providers = []
        for provider in EXCLUSIVE:
            for claim in claim_set.claims[provider]:
                volume_id = None
                if claim.token is not None:
                    claim.volume.hydrate()
                    volume_id = claim.volume.object_id
                providers.append({
                    "provider": provider, "sign_in_id": claim.sign_in_id, "name": claim.sign_in_name,
                    "reason": claim.reason, "lease_token": claim.token, "slot": claim.slot or None,
                    "volume": claim.volume_name or None, "volume_id": volume_id,
                    "environment": claim_set.environment if claim.token is not None else None,
                    "account_id": claim.account_id, "account_name": claim.account_name, "primary": claim.primary,
                })
        return {"providers": providers}

    def bind(self, token: str, sandbox_name: str, sandbox_id: str) -> bool:
        with _LOCK:
            return _claim.bind(self, token, sandbox_name, sandbox_id)

    def release(self, token: str) -> str:
        with _LOCK:
            return _settle.settle_token(self, token)

    def reconcile(self) -> dict[str, int]:
        with _LOCK:
            return _settle.reconcile(self)

    def status(self) -> list[dict[str, Any]]:
        """Every working copy, settled first. Names and states only."""
        self.reconcile()
        with self.database.read() as conn:
            rows = _schema.every(conn)
        return [
            {"provider": row["provider"], "environment": row["environment"], "slot": row["slot"] or None,
             "sandbox": row["sandbox_name"], "bound": bool(row["bound"]), "held": bool(row["held"])}
            for row in rows
        ]

    def import_logins(self) -> dict[str, Any]:
        with _LOCK:
            return _import.import_logins(self)


def default_service() -> WorkingCopies:
    return WorkingCopies(sign_ins())


def reconcile_on_read() -> None:
    """Settle finished sandboxes before a Sign-in read, so their copies are not shown as in use.

    A read never fails because of this: an error is logged and the read answers from the store as it stands.
    """
    try:
        default_service().reconcile()
    except Exception:  # noqa: BLE001 - a Modal or store outage must not take the Sign-in pages down
        logger.warning("Sign-in working copies could not be settled before a read; the read continues")


def held_for_profile(database: FactoryDatabase, profile: str) -> list[str]:
    """Descriptions of the working copies a Modal Profile still holds, for a removal's blockers. Reads the store only."""
    database.register_schema(_schema.SCHEMA_NAME, _schema.SCHEMA_SQL)
    with database.read() as conn:
        rows = conn.execute(
            "SELECT provider, slot, sandbox_name FROM sign_in_working_copies WHERE modal_profile = ? ORDER BY created",
            (profile,),
        ).fetchall()
    return [f"{layout_for(row['provider']).title} Sign-in working copy {row['slot'] or 'shared'} held by {row['sandbox_name']}"
            for row in rows]


def in_use_under(database: FactoryDatabase, provider: str, prefix: str) -> bool:
    """Whether any working copy of ``provider`` sits on a slot Volume under ``prefix``."""
    database.register_schema(_schema.SCHEMA_NAME, _schema.SCHEMA_SQL)
    with database.read() as conn:
        return bool(_schema.held_on_volumes(conn, provider, (volume_name(prefix, "A"), volume_name(prefix, "C"))))


__all__ = ["WorkingCopies", "default_service", "held_for_profile", "in_use_under"]
