"""One host-side Vercel connection and coordinated token refresh for every Factory component.

The connection lives in factory.db. The Factory Backend and the Deployment Backend's docs worker
both open that same file through ``VercelCredentials``. A short SQLite lease makes only one process
refresh an expiring access token; the others wait for the refreshed row instead of racing with a
rotated refresh token. The docs worker therefore publishes while the Factory Backend is stopped
and does not call the Factory Backend HTTP API.
"""

from __future__ import annotations

import os
import secrets
import time
from collections.abc import Callable
from typing import Any

from sandbox.vercel._device import DeviceFlow, Transport, VercelAuthError
from sandbox.vercel._errors import VercelError
from sandbox.vercel._store import VercelStore


def host_vercel_store() -> VercelStore:
    """Open the Factory Host's factory.db for Vercel connection reads and refreshes.

    On the Factory Host the CLI path is the live factory database. The Deployment Backend
    docs-worker sets FACTORY_STATE_DB_PATH to its read-write mount of that same directory.
    """
    from sandbox.apps._sqlite import resolve_cli_db_path

    return VercelStore(resolve_cli_db_path())


class VercelCredentials:
    """Read the host connection and refresh its access token once across processes."""

    def __init__(
        self,
        store: VercelStore,
        *,
        device: DeviceFlow | None = None,
        transport: Transport | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        refresh_margin: float = 60.0,
        lease_seconds: float = 30.0,
        wait_timeout: float = 35.0,
        wait_interval: float = 0.2,
    ):
        self.store = store
        self.clock = clock
        self.sleep = sleep
        self.refresh_margin = refresh_margin
        self.lease_seconds = lease_seconds
        self.wait_timeout = wait_timeout
        self.wait_interval = wait_interval
        self.device = device or DeviceFlow(transport, clock=clock)
        self.owner = f"{os.getpid()}-{secrets.token_hex(8)}"

    def connection(self) -> dict[str, Any] | None:
        return self.store.connection()

    def access_token(self) -> str:
        """Return a current access token, refreshing it under the cross-process lease when needed."""
        deadline = self.clock() + self.wait_timeout
        while True:
            now = self.clock()
            status, connection = self.store.claim_token_refresh(
                self.owner,
                fresh_after=now + self.refresh_margin,
                now=now,
                lease_until=now + self.lease_seconds,
            )
            if status == "missing":
                raise VercelError(
                    "Vercel is not connected. Sign in under Settings → Connections first.",
                    status=401,
                    code="not_connected",
                )
            if status == "fresh":
                return str(connection["access_token"])
            if status == "waiting":
                if self.clock() >= deadline:
                    raise VercelError(
                        "Vercel sign-in is being refreshed by another process. Try again shortly.",
                        status=503,
                        code="refresh_busy",
                    )
                self.sleep(self.wait_interval)
                continue
            try:
                return self._refresh(connection)
            finally:
                self.store.release_token_refresh(self.owner)

    def _refresh(self, connection: dict[str, Any]) -> str:
        refresh_token = connection.get("refresh_token")
        if not refresh_token:
            raise VercelError(
                "Vercel sign-in expired. Reconnect in Settings.",
                status=401,
                code="expired",
            )
        try:
            status, body = self.device.refresh(str(refresh_token))
        except VercelAuthError as exc:
            raise VercelError(str(exc), status=502) from None
        if status != 200 or not isinstance(body.get("access_token"), str) or not body["access_token"]:
            raise VercelError(
                "Vercel sign-in expired. Reconnect in Settings.",
                status=401,
                code="expired",
            )
        access_token = str(body["access_token"])
        rotated_refresh = str(body.get("refresh_token") or refresh_token)
        expires_at = self.clock() + int(body.get("expires_in") or 3600)
        saved = self.store.commit_token_refresh(
            self.owner,
            expected_access=str(connection["access_token"]),
            expected_refresh=str(refresh_token),
            access_token=access_token,
            refresh_token=rotated_refresh,
            expires_at=expires_at,
        )
        if saved and saved.get("access_token") == access_token:
            return access_token
        if saved and float(saved.get("expires_at") or 0) > self.clock() + self.refresh_margin:
            return str(saved["access_token"])
        raise VercelError(
            "Vercel sign-in changed while it was refreshing. Try again.",
            status=503,
            code="refresh_raced",
        )
