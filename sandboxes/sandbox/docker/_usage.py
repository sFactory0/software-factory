"""Saved Docker Cloud usage: account-scoped reads and one explicit Docker refresh."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from sandbox.apps._models import utc_now_iso
from sandbox.provider_snapshots import ProviderSnapshotStore, Snapshot, SnapshotService

from ._billing import BillingError, DockerBillingClient

DATASET = "docker-usage"

__all__ = ["DATASET", "DockerUsageError", "DockerUsageService", "account_scope"]


class DockerUsageError(RuntimeError):
    """A Docker usage operation cannot start with the current connection."""

    def __init__(self, message: str, *, status: int = 401) -> None:
        super().__init__(message)
        self.status = status


def account_scope(account: str) -> str:
    """One exact Docker account scope; a reconnect to another account cannot reuse it."""
    clean = (account or "").strip().casefold()
    return f"account:{clean or 'unknown'}"


def _usage_row(
    *, connected: bool, account_name: str | None, snapshot: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    values = snapshot or {}
    return {
        "connected": connected,
        "account_name": account_name,
        "available": bool(values.get("available", False)),
        "data": values.get("data"),
        "refreshed_at": values.get("refreshed_at"),
        "attempted_at": values.get("attempted_at"),
        "error": values.get("error"),
    }


def _disconnected() -> dict[str, Any]:
    return _usage_row(connected=False, account_name=None)


class DockerUsageService:
    """Read the saved summary; only ``refresh`` contacts Docker's billing API."""

    dataset = DATASET

    def __init__(
        self,
        snapshots: ProviderSnapshotStore,
        connection: Callable[[], Any],
        token: Callable[[], str],
        *,
        billing_factory: Callable[[str | Callable[[], str]], DockerBillingClient] = DockerBillingClient,
        clock: Callable[[], str] = utc_now_iso,
    ) -> None:
        self.connection = connection
        self.token = token
        self.billing_factory = billing_factory
        self.service = SnapshotService(snapshots, self.dataset, self._fetch, clock=clock)

    def _current(self) -> Any | None:
        try:
            return self.connection()
        except Exception:
            return None

    @staticmethod
    def _row(connection: Any, saved: Snapshot) -> dict[str, Any]:
        return _usage_row(
            connected=True,
            account_name=connection.account,
            snapshot=saved.as_dict(),
        )

    def snapshot(self) -> dict[str, Any]:
        connection = self._current()
        if connection is None:
            return _disconnected()
        saved = self.service.read(account_scope(connection.account))
        return self._row(connection, saved)

    def refresh(self) -> dict[str, Any]:
        connection = self._current()
        if connection is None:
            raise DockerUsageError(
                "Docker is not connected. Sign in with Docker in Factory Settings > Connections first."
            )
        saved = self.service.refresh(account_scope(connection.account))
        return self._row(connection, saved)

    def _fetch(self, scope: str) -> dict[str, Any]:
        connection = self._current()
        if connection is None:
            raise BillingError("Docker is not connected.")
        if account_scope(connection.account) != scope:
            raise BillingError("The Docker account changed. Refresh again for the connected account.")
        try:
            summary = self.billing_factory(self.token).summary()
        except BillingError:
            raise
        except Exception:
            raise BillingError("Could not load Docker Cloud billing. Try Refresh.") from None
        return {**summary, "account_name": connection.account}
