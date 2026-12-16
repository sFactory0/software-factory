"""Persistence for Sandbox termination evidence in the Factory State Store."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ._models import SandboxTermination, utc_now_iso

TERMINATION_RETENTION = timedelta(days=3)


def record_termination(store, termination: SandboxTermination) -> SandboxTermination:
    """Inserts or replaces one termination record and prunes expired evidence."""
    now = utc_now_iso()
    saved = termination.model_copy(update={"updated_at": now})
    store._validate_id(saved.sandbox_id)
    with store._tx() as conn:
        conn.execute(
            """
            INSERT INTO sandbox_terminations (sandbox_id, backend, updated_at, data_json)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(sandbox_id) DO UPDATE SET
                backend = excluded.backend,
                updated_at = excluded.updated_at,
                data_json = excluded.data_json
            """,
            (saved.sandbox_id, saved.backend, saved.updated_at, saved.model_dump_json()),
        )
        cutoff = (datetime.now(timezone.utc) - TERMINATION_RETENTION).isoformat()
        conn.execute("DELETE FROM sandbox_terminations WHERE updated_at < ?", (cutoff,))
    return saved


def get_termination(store, sandbox_id: str | None) -> SandboxTermination | None:
    """Loads one termination record; malformed rows are treated as absent."""
    if not sandbox_id:
        return None
    try:
        store._validate_id(sandbox_id)
    except ValueError:
        return None
    with store._tx(read_only=True) as conn:
        row = conn.execute(
            "SELECT data_json FROM sandbox_terminations WHERE sandbox_id = ?", (sandbox_id,)
        ).fetchone()
    if row is None:
        return None
    try:
        return SandboxTermination.model_validate_json(row[0])
    except Exception:  # noqa: BLE001
        return None


def list_terminations(store) -> list[SandboxTermination]:
    """Lists recent termination records newest first."""
    with store._tx(read_only=True) as conn:
        rows = conn.execute(
            "SELECT data_json FROM sandbox_terminations ORDER BY updated_at DESC"
        ).fetchall()
    records: list[SandboxTermination] = []
    for (raw,) in rows:
        try:
            records.append(SandboxTermination.model_validate_json(raw))
        except Exception:  # noqa: BLE001, S112
            continue
    return records


def delete_termination(store, sandbox_id: str | None) -> bool:
    """Removes one termination record, returning whether a row existed."""
    if not sandbox_id:
        return False
    try:
        store._validate_id(sandbox_id)
    except ValueError:
        return False
    with store._tx() as conn:
        return conn.execute(
            "DELETE FROM sandbox_terminations WHERE sandbox_id = ?", (sandbox_id,)
        ).rowcount > 0


def prune_terminations(store, *, now: datetime | None = None) -> int:
    """Removes termination records older than retention; returns the count removed."""
    cutoff = ((now or datetime.now(timezone.utc)) - TERMINATION_RETENTION).isoformat()
    with store._tx() as conn:
        return conn.execute("DELETE FROM sandbox_terminations WHERE updated_at < ?", (cutoff,)).rowcount
