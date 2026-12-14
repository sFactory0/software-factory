"""Long-running one-kind durable queue consumer."""

import argparse
from contextlib import nullcontext
import logging
import os
import shutil
import threading
import time

from sandbox.factory_reservations import ReservationConflict, ReservationLedger, deploy_kind_scope, held
from sandbox.host_key import HostKeyError
from ._sqlite import deployment_root
from sandbox.deployments._kinds import DEPLOY_KINDS
from ._store import DeploymentStore
from ._execution import execute_job
from ._locks import target_lock

LOG = logging.getLogger("deployment-worker")


def _free_bytes() -> int | None:
    try:
        return shutil.disk_usage(deployment_root()).free
    except OSError:
        return None


def _record_heartbeat(database, kind: str) -> None:
    try:
        database.heartbeat(kind, f"pid-{os.getpid()}", free_bytes=_free_bytes())
    except Exception:
        pass  # A status write must never stop the queue consumer.


def _heartbeat(database, kind: str, done: threading.Event, interval: float = 5.0) -> None:
    """Keeps the API's worker status fresh even while one long host operation runs."""
    while not done.is_set():
        _record_heartbeat(database, kind)
        if done.wait(interval):
            break


def _settle_start_failure(database, kind: str, record, exc: Exception) -> None:
    """Finalizes a claim that failed before any target mutation, so the queue cannot stall."""
    current = database.get(kind, record.deploy_id)
    if current is None:
        return
    if current.status == "queued" and not current.claimed_by:
        error = (str(exc) if isinstance(exc, HostKeyError) else
                 f"Deployment could not start ({type(exc).__name__}); inspect worker configuration and logs.")
        database.update(kind, record.deploy_id, status="failed", current_label="Could not start deployment",
                        error=error)
        return
    if (current.status == "cloning" and current.claimed_by and not current.logs
            and current.current_label == f"Queued {kind} deployment"):
        database.update(kind, record.deploy_id, status="failed", current_label="Could not start deployment",
                        error=f"Deployment could not start ({type(exc).__name__}); inspect worker logs and retry.",
                        claimed_by=None)


def _execute_under_reservation(database, kind: str, deploy_id: str) -> None:
    """Runs the job while it holds its factory's reservation (ADR 0188). A reservation held elsewhere raises ReservationConflict."""
    scope = deploy_kind_scope(kind)
    guard = nullcontext() if scope is None else held(
        ReservationLedger(), scope=scope, purpose=f"Deployment {kind} {deploy_id}", owner="deployment worker",
    )
    with guard:
        execute_job(database, kind, deploy_id)


def run(kind: str, *, store=None, stop=lambda: False, idle_seconds: float = 1.0,
        heartbeat_seconds: float = 5.0):
    database = store or DeploymentStore()
    _record_heartbeat(database, kind)
    done = threading.Event()
    heartbeat = threading.Thread(
        target=_heartbeat, args=(database, kind, done, heartbeat_seconds), daemon=True,
    )
    heartbeat.start()
    try:
        while not stop():
            # Check periodically: another kind may have held the shared VPS lock at
            # startup. Contention never counts as evidence that an execution is orphaned.
            try:
                with target_lock(kind, blocking=False):
                    database.mark_interrupted([kind])
            except BlockingIOError:
                pass
            record = database.next_queued(kind)
            if record is None:
                time.sleep(idle_seconds)
                continue
            if not database.control_status().get("enabled", True):
                time.sleep(idle_seconds)
                continue
            try:
                _execute_under_reservation(database, kind, record.deploy_id)
            except ReservationConflict:
                # An operator session owns the factory. The job stays queued and starts when that reservation is released.
                time.sleep(idle_seconds)
                continue
            except Exception as exc:
                LOG.error("Deployment %s/%s stopped (%s)", kind, record.deploy_id, type(exc).__name__)
                _settle_start_failure(database, kind, record, exc)
                time.sleep(idle_seconds)
    finally:
        done.set()
        heartbeat.join(timeout=1.0)


def main():
    parser = argparse.ArgumentParser(description="Run a Factory Host deployment worker")
    parser.add_argument("--kind", choices=[kind.name for kind in DEPLOY_KINDS], required=True)
    args = parser.parse_args()
    run(args.kind)


if __name__ == "__main__":
    main()
