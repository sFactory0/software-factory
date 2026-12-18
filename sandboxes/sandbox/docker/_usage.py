"""Saved Docker Cloud usage: account-scoped reads and one explicit Docker refresh."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sandbox.apps._models import utc_now_iso
from sandbox.provider_snapshots import ProviderSnapshotStore, Snapshot, SnapshotService

from ._billing import BillingError, DockerBillingClient
from ._errors import DockerAuthError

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


def _disconnected() -> dict[str, Any]:
    return {
        "connected": False,
        "account_name": None,
        "available": False,
        "data": None,
        "refreshed_at": None,
        "attempted_at": None,
        "error": None,
    }


class DockerUsageService:
    """Read the saved summary; only ``refresh`` contacts Docker's billing API."""

    dataset = DATASET

    def __init__(
        self,
        snapshots: ProviderSnapshotStore,
        connection: Callable[[], Any],
        token: Callable[[], str],
        *,
        billing_factory: Callable[[str], DockerBillingClient] = DockerBillingClient,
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
        snapshot = saved.as_dict()
        return {
            "connected": True,
            "account_name": connection.account,
            "available": snapshot["available"],
            "data": snapshot["data"],
            "refreshed_at": snapshot["refreshed_at"],
            "attempted_at": snapshot["attempted_at"],
            "error": snapshot["error"],
        }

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
            token = self.token()
        except DockerAuthError as exc:
            raise BillingError(str(exc)) from None
        except Exception:
            raise BillingError(
                "The Docker Connection could not be used. Sign in with Docker in Factory Settings > Connections."
            ) from None
        try:
            summary = self.billing_factory(token).summary()
        except BillingError:
            raise
        except Exception:
            raise BillingError("Could not load Docker Cloud billing. Try Refresh.") from None
        if not summary.get("account_name"):
            summary = {**summary, "account_name": connection.account}
        return summary
