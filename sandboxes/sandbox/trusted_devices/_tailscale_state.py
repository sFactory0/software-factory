"""Atomic access to the Tailscale connection state in FactoryStateStore's factory.db."""

from __future__ import annotations

from collections.abc import Callable

from ._tailscale_models import TailscaleState

KEY = "tailscale_connection"


class _LegacyState(TailscaleState):
    """The retired OAuth client record, read once so its secret can be removed."""

    credentials: dict | None = None


def migrate(store) -> None:
    """Drop the retired OAuth client secret; the Factory Host node state is kept."""
    with store._tx() as conn:
        legacy = store._db_get_singleton(conn, KEY, _LegacyState)
        if legacy is None or legacy.credentials is None:
            return
        clean = TailscaleState(
            host=legacy.host,
            peers=legacy.peers,
            scanned_at=legacy.scanned_at,
            revision=legacy.revision + 1,
        )
        store._db_put_singleton(conn, KEY, clean)


def read(store) -> TailscaleState:
    with store._tx(read_only=True) as conn:
        return store._db_get_singleton(conn, KEY, TailscaleState) or TailscaleState()


def modify(store, fn: Callable[[TailscaleState], TailscaleState]) -> TailscaleState:
    with store._tx() as conn:
        for path in (store.db_path, store.db_path.with_name(store.db_path.name + "-wal"),
                     store.db_path.with_name(store.db_path.name + "-shm")):
            try:
                path.chmod(0o600)
            except FileNotFoundError:
                pass
        current = store._db_get_singleton(conn, KEY, TailscaleState) or TailscaleState()
        updated = fn(current.model_copy(deep=True))
        if updated == current:
            return current
        updated.revision = current.revision + 1
        store._db_put_singleton(conn, KEY, updated)
        return updated
