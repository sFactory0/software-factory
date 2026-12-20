"""Single-host scheduler and Docker-owning Automation worker process."""
from __future__ import annotations

import fcntl
import os
import signal
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from sandbox.apps import FactoryStateStore
from sandbox.automations import AutomationConflict, AutomationStore, dispatch_due
from sandbox.automations._models import Readiness, WORKER_SLOT_STATUSES
from sandbox.automations._recovery import inspection_updates, inspect_host_recovery
from sandbox.issue_workspace import IssueWorkspaceStore, SessionConflict

from ._checks import RuntimeCheckQueue
from ._integration import make_runtime_executor, make_verification_executor

ACTIVE = WORKER_SLOT_STATUSES
# A queued run that waits for an eligible Sign-in is retried by the dispatch loop after this delay.
WAIT_RETRY_SECONDS = 60


class AutomationWorker:
    def __init__(self, factory_store, automation_store, executor, *, poll_seconds=5,
                 lease_seconds=60, verification_store=None, verification_executor=None):
        self.factory_store = factory_store
        self.store = automation_store
        self.executor = executor
        self.verification_store = verification_store
        self.verification_executor = verification_executor
        self.checks = RuntimeCheckQueue(factory_store.database, automations=automation_store)
        self.poll_seconds = poll_seconds
        self.lease_seconds = lease_seconds
        self.owner = uuid.uuid4().hex
        self.stop = threading.Event()
        self._retry_at: dict[str, float] = {}

    def _touch_heartbeat(self) -> None:
        try:
            path = Path(self.factory_store.root_dir) / "automation-worker.heartbeat"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{time.time():.3f}\n", encoding="utf-8")
        except Exception:
            pass

    def run_once(self, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        self._touch_heartbeat()
        dispatch_due(self.store, now=now)
        if self._process_check():
            return True
        if self._process_verification(now):
            return True
        return self._process_run(now)

    def _process_check(self) -> bool:
        claimed = self.checks.claim()
        if claimed is None:
            return False
        task_id, revision = claimed
        task = self.store.get_task(task_id)
        try:
            if task is None or task.revision != revision:
                return True
            result = self.executor.check(task.model_copy(deep=True))
            readiness = Readiness.model_validate(result["readiness"])
            current = self.store.get_task(task_id)
            if current and current.revision == revision:
                pinned = result.get("image_digest") if readiness.ready else None
                updated = current.model_copy(update={"readiness": readiness, "image_digest": pinned})
                self.store.set_task(updated)
        except Exception:
            current = self.store.get_task(task_id)
            if current and current.revision == revision:
                self.store.set_task(current.model_copy(update={
                    "readiness": {"ready": False, "detail": "Runtime check failed on Factory Host", "checks": []},
                    "image_digest": None,
                }))
        finally:
            self.checks.finish(task_id, revision)
        return True

    def _process_run(self, now: datetime) -> bool:
        for run in self.store.list_runs_by_status(("queued",), oldest_first=True):
            if self._retry_at.get(run.id, 0.0) > now.timestamp():
                continue  # waiting for an eligible Sign-in; other queued runs still proceed
            claimed = self.store.claim_worker_run(run.id, self.owner, now, self.lease_seconds)
            if claimed:
                current, fence = claimed
                self._retry_at.pop(run.id, None)
                self._execute(current, fence, now)
                return True
        return False

    def _process_verification(self, now: datetime) -> bool:
        if self.verification_store is None or self.verification_executor is None:
            return False
        claimed = self.verification_store.claim_queued(
            self.owner, now, self.lease_seconds
        )
        if not claimed:
            return False
        session, fence = claimed
        try:
            with self._lease_heartbeat(session.id, fence):
                updates = self.verification_executor.execute(session, fence=fence)
                if not isinstance(updates, dict):
                    raise ValueError("Verification executor returned invalid updates")
                latest = self.verification_store.get(session.id)
                if latest and latest.state != "cancelled":
                    self.verification_store.update_session(session.id, fence=fence, **updates)
        except (AutomationConflict, SessionConflict):
            # A newer worker owns the lease now; leave its session state alone.
            pass
        except Exception as exc:
            latest = self.verification_store.get(session.id)
            if latest and latest.state not in {"cancelled"}:
                try:
                    self.verification_store.update_session(
                        session.id, fence=fence, state="failed", failure_stage="execution",
                        error=f"Verification worker failed: {type(exc).__name__}: {exc}"[:2000],
                        finished_at=datetime.now(timezone.utc).isoformat(),
                    )
                except (AutomationConflict, SessionConflict):
                    pass
        finally:
            self.verification_store.release(session.id, fence)
        return True

    def _heartbeat(self, run_id: str, fence: int, done: threading.Event) -> None:
        while not done.wait(15):
            self._touch_heartbeat()
            if not self.store.renew_host_lease(run_id, fence, time.time(), self.lease_seconds):
                return

    @contextmanager
    def _lease_heartbeat(self, run_id: str, fence: int):
        done = threading.Event()
        heartbeat = threading.Thread(target=self._heartbeat, args=(run_id, fence, done), daemon=True)
        heartbeat.start()
        try:
            yield
        finally:
            done.set()
            heartbeat.join(timeout=1)

    def _execute(self, run, fence: int, now: datetime | None = None) -> None:
        try:
            with self._lease_heartbeat(run.id, fence):
                task = self.store.get_run_snapshot(run.id)
                updates = self.executor.execute(task, run, fence=fence)
                if not isinstance(updates, dict):
                    raise ValueError("Runtime executor returned invalid updates")
                latest = self.store.get_run(run.id)
                if latest and latest.status != "cancelled":
                    self.store.update_run(run.id, fence=fence, **updates)
                    if updates.get("status") == "queued":
                        self._retry_at[run.id] = (now or datetime.now(timezone.utc)).timestamp() + WAIT_RETRY_SECONDS
        except AutomationConflict:
            # The lease expired or a successor fenced this worker. Do not write over it.
            pass
        except Exception as exc:
            latest = self.store.get_run(run.id)
            if latest and latest.status not in {"cancelled", "cancel_requested"}:
                try:
                    self.store.update_run(
                        run.id, fence=fence, status="failed",
                        error=f"Automation runtime failed: {type(exc).__name__}: {exc}",
                        finished_at=datetime.now(timezone.utc).isoformat(),
                        **inspection_updates(
                            inspect_host_recovery(self.factory_store.root_dir, run)
                        ),
                    )
                except AutomationConflict:
                    pass
        finally:
            self.store.release_host_lease(run.id, fence)

    def recover_active(self) -> None:
        for run in self.store.list_runs_by_status(tuple(ACTIVE), oldest_first=True):
            now = datetime.now(timezone.utc)
            fence = self.store.claim_host_lease(run.id, self.owner, now.timestamp(), self.lease_seconds)
            if fence is None:
                continue
            task = self.store.get_run_snapshot(run.id)
            released = False
            try:
                with self._lease_heartbeat(run.id, fence):
                    updates = self.executor.recover(task, run, fence=fence)
                    if not isinstance(updates, dict):
                        updates = {"status": "interrupted", "error": "Runtime container was lost", "finished_at": now.isoformat()}
                    if "checkout_survived" not in updates:
                        updates.update(
                            inspection_updates(
                                inspect_host_recovery(self.factory_store.root_dir, run)
                            )
                        )
                    self.store.update_run(run.id, fence=fence, **updates)
                    refreshed = self.store.get_run(run.id)
                if refreshed and refreshed.status in ACTIVE:
                    released = True
                    self._execute(refreshed, fence)
            except AutomationConflict:
                # A newer worker owns the lease now; leave its run state alone.
                pass
            except Exception:
                try:
                    self.store.update_run(run.id, fence=fence, status="interrupted",
                                          error="Runtime container was lost during worker recovery",
                                          finished_at=datetime.now(timezone.utc).isoformat())
                except AutomationConflict:
                    pass
            finally:
                if not released:
                    self.store.release_host_lease(run.id, fence)
        if self.verification_store is not None:
            self.verification_store.recover_incomplete()

    def serve(self) -> None:
        self.checks.recover_claims()
        self._touch_heartbeat()
        while not self.stop.is_set():
            if not self.run_once():
                self.stop.wait(self.poll_seconds)


def run_worker() -> None:
    factory_store = FactoryStateStore()
    docker_worker = os.environ.get("FACTORY_AUTOMATION_DOCKER_WORKER") == "1"
    host_state = os.environ.get("FACTORY_AUTOMATION_HOST_STATE_DIR")
    if docker_worker and (not host_state or not Path(host_state).is_absolute()):
        raise RuntimeError("FACTORY_AUTOMATION_HOST_STATE_DIR must be an absolute host path for Docker runtime binds")
    lock_path = factory_store.root_dir / "automation-worker.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("An Automation worker already holds the host state lock") from None
        automation_store = AutomationStore(factory_store.database)
        executor = make_runtime_executor(factory_store, automation_store)
        verification_store = IssueWorkspaceStore(factory_store.database, automations=automation_store)
        verification_executor = make_verification_executor(
            factory_store, verification_store
        )
        worker = AutomationWorker(
            factory_store, automation_store, executor,
            verification_store=verification_store,
            verification_executor=verification_executor,
        )
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_args: worker.stop.set())
        worker.recover_active()
        worker.serve()


if __name__ == "__main__":
    run_worker()
