"""Worker lifecycle and its no-new-flow reconciliation boundary."""

import threading
import time

from sandbox.apps import FactoryStateStore
from sandbox.device_signins import _service, _store
from sandbox.device_signins._models import DeviceRecord
from sandbox.device_signins._worker import DeviceWorker, start_worker
import pytest

pytestmark = pytest.mark.slow_sandbox


def test_worker_observes_only_enrolled_live_records_and_never_starts_or_revives_removed(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    live = DeviceRecord(id="live", environment_id="env-a", name="A", status="waiting_for_approval",
                        account_user_id="acct")
    removed = DeviceRecord(id="gone", environment_id="env-b", name="B", status="removed",
                           account_user_id="acct")
    _store.modify(store, lambda state: (state.devices.extend([live, removed]) or state))
    refreshed = []
    monkeypatch.setattr(_service, "refresh", lambda state, device_id, *_args: refreshed.append(device_id))
    DeviceWorker(store).step()
    assert refreshed == ["live"]
    assert [row.status for row in _store.read(store).devices] == ["waiting_for_approval", "removed"]


def test_started_worker_stops_cleanly_on_server_lifespan_shutdown(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    stepped = threading.Event()
    monkeypatch.setattr(DeviceWorker, "step", lambda self: stepped.set())
    stop = start_worker(store, interval_secs=0.01)
    assert stepped.wait(1)
    started = time.monotonic()
    stop()
    assert time.monotonic() - started < 1


def test_worker_uses_slower_idle_cadence_and_preserves_terminal_outcome_on_disconnect(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    row = DeviceRecord(id="ready", environment_id="env", name="Device", status="ready",
                       attempt={"phase": "succeeded", "authorization_url": None})
    _store.modify(store, lambda state: (state.devices.append(row) or state))
    clock, calls = [100.0], []
    def unavailable(*args):
        calls.append(True)
        raise _service.DeviceSignInError("Sign in to T3 Connect again.", code="unauthorized")
    monkeypatch.setattr("sandbox.device_signins._worker.time.monotonic", lambda: clock[0])
    monkeypatch.setattr(_service, "refresh", unavailable)
    worker = DeviceWorker(store)
    worker.step()
    clock[0] += 3
    worker.step()
    assert len(calls) == 1
    clock[0] += 30
    worker.step()
    assert len(calls) == 2
    saved = _store.read(store).devices[0]
    assert saved.status == "reauth_required"
    assert saved.attempt["phase"] == "succeeded"
    # An explicit new attempt is observed promptly even during the idle interval.
    _store.modify(store, lambda state: (setattr(state.devices[0], "generation", 1) or state))
    clock[0] += 3
    worker.step()
    assert len(calls) == 3
