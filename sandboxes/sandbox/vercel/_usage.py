"""Saved Vercel account/team usage, refreshed only when the operator asks."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Callable

from sandbox.provider_snapshots import ProviderSnapshotStore, SnapshotService, scope_key

from ._billing import BillingError, VercelBillingClient, summarize
from ._service import VercelError


class VercelUsageService:
    """Read the saved summary; ``refresh`` is the only path that contacts Vercel."""

    dataset = "vercel-usage"

    def __init__(
        self,
        snapshots: ProviderSnapshotStore,
        connection: Callable[[], dict[str, Any] | None],
        token: Callable[[], str],
        *,
        clock: Callable[[], datetime] | None = None,
        billing_factory: Callable[..., VercelBillingClient] = VercelBillingClient,
    ):
        self.snapshots = snapshots
        self.connection = connection
        self.token = token
        self.clock = clock or (lambda: datetime.now(UTC))
        self.billing_factory = billing_factory
        self.service = SnapshotService(snapshots, self.dataset, self._fetch)

    def current_scope(self) -> tuple[str, str | None, str]:
        connection = self.connection()
        if connection is None:
            return "personal", None, "Vercel account"
        team_id = str(connection.get("team_id") or "").strip() or None
        label = (
            str(connection.get("team_name") or connection.get("team_slug") or "Vercel team")
            if team_id
            else str(connection.get("account_name") or connection.get("account_email") or "Vercel account")
        )
        return scope_key(team_id), team_id, label

    def snapshot(self) -> dict[str, Any]:
        scope, _team_id, label = self.current_scope()
        saved = self.service.read(scope)
        row = saved.as_dict()
        row["connected"] = self.connection() is not None
        row["scope_label"] = label
        if not saved.available and saved.error is None:
            row["error"] = "No Vercel usage has been refreshed yet. Click Refresh."
        return row

    def refresh(self) -> dict[str, Any]:
        if self.connection() is None:
            raise VercelError("Vercel is not connected. Sign in under Settings → Connections first.", status=401)
        scope, _team_id, label = self.current_scope()
        saved = self.service.refresh(scope)
        row = saved.as_dict()
        row["connected"] = True
        row["scope_label"] = label
        return row

    def _fetch(self, scope: str) -> dict[str, Any]:
        connection = self.connection()
        if connection is None:
            raise BillingError("Vercel is not connected.")
        team_id = str(connection.get("team_id") or "").strip() or None
        if scope != scope_key(team_id):
            raise BillingError("The Vercel scope changed. Refresh again for the selected team.")
        label = (
            str(connection.get("team_name") or connection.get("team_slug") or "Vercel team")
            if team_id
            else str(connection.get("account_name") or connection.get("account_email") or "Vercel account")
        )
        now = self.clock()
        start, end = _month_bounds(now)
        client = self.billing_factory(self.token(), team_id=team_id)
        try:
            charges = client.charges(start, end)
            commitments = client.contract_commitments(start, end)
        except BillingError as exc:
            raise BillingError(str(exc)) from None
        return summarize(
            charges, period_start=start, period_end=end, scope_label=label,
            commitments=commitments,
        )


def _month_bounds(now: datetime) -> tuple[str, str]:
    start = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start.isoformat().replace("+00:00", "Z"), end.isoformat().replace("+00:00", "Z")
