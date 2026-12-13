"""Durable, scope-isolated snapshots of provider data.

A read returns the last successful result and never contacts GitHub or Vercel. Only
an explicit refresh calls ``fetch``. A failed refresh keeps the previous payload and
timestamp for the same scope and records the error separately.
"""

from ._service import Snapshot, SnapshotError, SnapshotService, scope_key
from ._store import ProviderSnapshotStore

__all__ = ["ProviderSnapshotStore", "Snapshot", "SnapshotError", "SnapshotService", "scope_key"]
