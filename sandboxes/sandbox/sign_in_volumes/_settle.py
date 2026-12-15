"""Settling working copies: collect what has stopped, keep what runs, hold what cannot be confirmed.

Each path is safe to repeat. A save, release or wipe that fails leaves a row the next pass settles, and a held
exclusive copy keeps its slot until an operator recovers the Sign-in.
"""

from __future__ import annotations

import logging
from typing import Any

import modal

from sandbox.sign_ins import Lease, LeaseLost

from . import _schema
from ._layout import LAUNCH_GRACE_SECONDS, LEASE_SECONDS, layout_for, sandbox_tag
from ._modal import ABSENT, RUNNING, STOPPED, UNKNOWN
from ._staging import read_back, wipe

logger = logging.getLogger(__name__)
_MISSING = (FileNotFoundError, modal.exception.NotFoundError)


def reconstruct(service: Any, row: Any) -> tuple[Lease, str] | None:
    """The lease a working-copy row stands for, rebuilt from the store's public view, with the Sign-in's state.

    None when the Sign-in no longer exists: its last lease has ended, so there is nothing to save to.
    """
    try:
        view = service.signs.sign_in(row["sign_in_id"])
    except KeyError:
        return None
    lease = Lease(
        token=row["lease_token"], sign_in_id=view["id"], account_id=view["account_id"], provider=view["provider"],
        sharing=view["sharing"], sign_in_name=view["name"], account_name=view["account_name"],
        identity=view["identity"], consumer_kind="modal_sandbox", consumer_label=row["sandbox_name"],
        files={}, external_ref=row["sandbox_name"], _database=service.database, _clock=service.signs.now,
    )
    return lease, view["state"]


def settle_token(service: Any, token: str) -> str:
    """Settle one copy as a failed launch: an unbound copy whose sandbox never existed is given back at once."""
    with service.database.read() as conn:
        row = _schema.get(conn, token)
    return "unknown" if row is None else settle(service, row, rollback=True)


def reconcile(service: Any) -> dict[str, int]:
    with service.database.read() as conn:
        rows = _schema.every(conn)
    counts: dict[str, int] = {}
    for row in rows:
        try:
            outcome = settle(service, row, rollback=False)
        except Exception:  # noqa: BLE001 - one copy's failure must not stop the others from settling
            logger.warning("A Sign-in working copy could not be settled and stays as it is")
            outcome = "error"
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


def settle(service: Any, row: Any, *, rollback: bool) -> str:
    exclusive = bool(row["slot"])
    resolved = reconstruct(service, row)
    if resolved is None:
        return _forget(service, row, wipe_slot=exclusive)
    lease, state = resolved
    if row["held"] or (exclusive and state == "unknown"):
        return _probe_held(service, row, lease)
    verdict = _verdict(service, row)
    if verdict == RUNNING:
        return _renew(service, row, lease)
    if verdict not in STOPPED:
        return _hold(service, row, lease, f"Could not confirm that sandbox {row['sandbox_name']} stopped")
    if verdict == ABSENT and not row["bound"]:
        launching = not rollback and service.now() - row["created"] < LAUNCH_GRACE_SECONDS
        if launching:
            return "launching"
        return _collect(service, row, lease, save=False)  # Nothing ran, so the stored copy is still the true one.
    return _collect(service, row, lease, save=True)


def _collect(service: Any, row: Any, lease: Lease, *, save: bool) -> str:
    exclusive = bool(row["slot"])
    if exclusive and save:
        try:
            files = read_back(_volume(service, row), layout_for(row["provider"]))
        except Exception:  # noqa: BLE001 - an unreadable copy is an uncertain outcome, never a silent release
            return _hold(service, row, lease, "Could not read the working copy back after the sandbox stopped")
        try:
            lease.save(files)
        except LeaseLost:
            return _forget(service, row, wipe_slot=True)
        except Exception:  # noqa: BLE001 - a failed save is held, so the stored copy is not overwritten blind
            return _hold(service, row, lease, "Could not save the working copy back to the Factory Host")
    try:
        lease.release()
    except LeaseLost:
        return _forget(service, row, wipe_slot=exclusive)
    except RuntimeError:
        return "held"  # Held in the store: only an operator's recovery clears it, and then the slot is wiped.
    except Exception:  # noqa: BLE001 - the next pass retries the release
        return "kept"
    return _forget(service, row, wipe_slot=exclusive)


def _probe_held(service: Any, row: Any, lease: Lease) -> str:
    """A held copy keeps its slot until recovery. Binding is a harmless probe: it fails only once the lease is gone."""
    try:
        lease.bind(row["sandbox_name"])
    except LeaseLost:
        return _forget(service, row, wipe_slot=bool(row["slot"]))
    return "held"


def _renew(service: Any, row: Any, lease: Lease) -> str:
    try:
        lease.renew(LEASE_SECONDS)
    except LeaseLost:
        return _forget(service, row, wipe_slot=bool(row["slot"]))
    except RuntimeError:
        return "held"
    return "running"


def _hold(service: Any, row: Any, lease: Lease, reason: str) -> str:
    try:
        lease.hold(reason)
    except LeaseLost:
        return _forget(service, row, wipe_slot=bool(row["slot"]))
    with service.database.transaction() as conn:
        _schema.update(conn, row["lease_token"], held=1)
    return "held"


def _forget(service: Any, row: Any, *, wipe_slot: bool) -> str:
    """The lease is gone: wipe the slot's blobs (exclusive only) and free its row. A failed wipe keeps the row."""
    if wipe_slot and not _wiped(service, row):
        return "wipe_pending"
    with service.database.transaction() as conn:
        _schema.delete(conn, row["lease_token"])
    return "collected"


def _wiped(service: Any, row: Any) -> bool:
    try:
        volume = _volume(service, row)
    except _MISSING:
        return True  # The Volume is gone, so nothing is left to wipe.
    except Exception:  # noqa: BLE001 - keep the row so a later pass wipes it
        return False
    try:
        wipe(volume, layout_for(row["provider"]))
    except Exception:  # noqa: BLE001 - keep the row so a later pass wipes it
        return False
    return True


def _volume(service: Any, row: Any) -> Any:
    client = service.modal.client_for(row["modal_profile"])
    return service.modal.volume(row["volume"], client=client, environment=row["environment"], create=False)


def _verdict(service: Any, row: Any) -> str:
    try:
        client = service.modal.client_for(row["modal_profile"])
        return service.modal.liveness(client=client, environment=row["environment"], app=row["sandbox_app"],
                                      name=row["sandbox_name"], sandbox_id=row["sandbox_id"],
                                      tag=sandbox_tag(row["provider"]))
    except Exception:  # noqa: BLE001 - a stop that cannot be confirmed is held, never assumed
        return UNKNOWN
