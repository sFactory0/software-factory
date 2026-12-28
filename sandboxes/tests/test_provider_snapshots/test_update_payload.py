"""ProviderSnapshotStore.update_payload updates only existing payloads and preserves timestamps/errors."""

from __future__ import annotations

from sandbox.provider_snapshots import ProviderSnapshotStore
import pytest

pytestmark = pytest.mark.slow_sandbox


def test_update_payload_replaces_payload_and_preserves_timestamps_and_absent_row_creates_nothing(tmp_path):
    store = ProviderSnapshotStore(tmp_path / "factory.db")
    assert store.update_payload("dataset", "scope", {"value": 1}) is None
    assert store.read("dataset", "scope") is None

    first = store.save_success("dataset", "scope", {"value": 1}, "2026-12-27T09:00:00+00:00")
    updated = store.update_payload("dataset", "scope", {"value": 2})

    assert updated["payload"] == {"value": 2}
    assert updated["refreshed_at"] == first["refreshed_at"] == "2026-12-27T09:00:00+00:00"
    assert updated["attempted_at"] == first["attempted_at"] == "2026-12-27T09:00:00+00:00"
    assert updated["error"] is None

    store.save_failure("dataset", "scope", "fixed failure", "2026-12-27T09:05:00+00:00")
    after_failure = store.update_payload("dataset", "scope", {"value": 3})

    assert after_failure["payload"] == {"value": 3}
    assert after_failure["refreshed_at"] == "2026-12-27T09:00:00+00:00"
    assert after_failure["attempted_at"] == "2026-12-27T09:05:00+00:00"
    assert after_failure["error"] == "fixed failure"
    assert store.read("other", "scope") is None
