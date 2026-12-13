"""Read-only saved snapshots and one explicit refresh transition."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sandbox.apps._models import utc_now_iso

from ._store import ProviderSnapshotStore


class SnapshotError(ValueError):
    """A refresh could not produce a usable snapshot."""


def scope_key(team_id: str | None) -> str:
    """An exact provider scope key: one team, or the personal account."""
    clean = (team_id or "").strip()
    return f"team:{clean}" if clean else "personal"


@dataclass(frozen=True)
class Snapshot:
    dataset: str
    scope: str
    available: bool
    data: dict[str, Any] | None
    refreshed_at: str | None
    attempted_at: str | None
    error: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset,
            "scope": self.scope,
            "available": self.available,
            "data": self.data,
            "refreshed_at": self.refreshed_at,
            "attempted_at": self.attempted_at,
            "error": self.error,
        }


class SnapshotService:
    """Durable provider snapshots: reads never call the provider; refresh is explicit."""

    def __init__(
        self,
        store: ProviderSnapshotStore,
        dataset: str,
        fetch: Callable[[str], dict[str, Any]],
        *,
        clock: Callable[[], str] = utc_now_iso,
    ):
        self.store = store
        self.dataset = dataset.strip()
        self.fetch = fetch
        self.clock = clock

    def read(self, scope: str) -> Snapshot:
        row = self.store.read(self.dataset, scope)
        if row is None:
            return Snapshot(self.dataset, scope, False, None, None, None, None)
        payload = row.get("payload")
        return Snapshot(
            dataset=self.dataset,
            scope=scope,
            available=isinstance(payload, dict),
            data=payload if isinstance(payload, dict) else None,
            refreshed_at=row.get("refreshed_at"),
            attempted_at=row.get("attempted_at"),
            error=row.get("error"),
        )

    def refresh(self, scope: str) -> Snapshot:
        attempted = self.clock()
        try:
            data = self.fetch(scope)
            if not isinstance(data, dict):
                raise SnapshotError("The provider returned an unreadable snapshot.")
        except Exception as exc:  # noqa: BLE001 - the previous snapshot must survive any refresh error
            message = str(exc).strip() or type(exc).__name__
            self.store.save_failure(self.dataset, scope, message, attempted)
            return self.read(scope)
        self.store.save_success(self.dataset, scope, data, attempted)
        return self.read(scope)
