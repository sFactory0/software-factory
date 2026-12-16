"""Durable saved state for the latest Core Deployment Stack action in Factory Backend's factory.db."""

from __future__ import annotations

from typing import Any

from sandbox.apps._models import utc_now_iso
from sandbox.provider_snapshots import ProviderSnapshotStore

DATASET = "deployment-stack"
SCOPE = "live"


class DeploymentStackStore:
    def __init__(self, snapshots: ProviderSnapshotStore):
        self.snapshots = snapshots

    def load(self) -> dict[str, Any]:
        row = self.snapshots.read(DATASET, SCOPE)
        payload = row.get("payload") if row else None
        return dict(payload) if isinstance(payload, dict) else {}

    def save(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.snapshots.save_success(DATASET, SCOPE, payload, utc_now_iso())
        return payload


def default_store() -> DeploymentStackStore:
    from sandbox.apps._store import get_default_store

    return DeploymentStackStore(ProviderSnapshotStore(get_default_store().database))
