"""The enable/pause audit is independent of run retention and bounded to ten changes."""

from datetime import datetime, timedelta, timezone

from sandbox.apps._store import FactoryStateStore
from sandbox.quotas import _state


def test_only_actual_changes_are_timestamped_and_last_ten_survive(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    now = datetime(2026, 11, 30, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(_state, "utc_now", lambda: now)
    assert store.get_quota_state().settings_history == []
    assert store.set_quota_enabled(True).settings_history == []
    for step in range(12):
        now += timedelta(minutes=1)
        enabled = step % 2 == 1
        state = store.set_quota_enabled(enabled)
        assert state.settings_history[0].changed_at == now
        assert state.settings_history[0].enabled is enabled
        # Repeated requests for the same state do not invent another change.
        assert store.set_quota_enabled(enabled).settings_history == state.settings_history
    # The audit survives a process restart and the age limit on run history.
    now += timedelta(days=4)
    restored = FactoryStateStore(tmp_path).get_quota_state()
    assert len(restored.settings_history) == 10
    assert [change.enabled for change in restored.settings_history] == [True, False] * 5
    assert restored.settings_history[-1].changed_at == now - timedelta(days=4, minutes=9)
