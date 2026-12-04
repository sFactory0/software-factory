"""Long-running one-kind durable queue consumer."""

import argparse
import logging
import os
import time

from sandbox.host_key import HostKeyError
from ._store import DeploymentStore
from ._execution import execute_job
from ._locks import target_lock

LOG = logging.getLogger("deployment-worker")


def run(kind: str, *, store=None, stop=lambda: False, idle_seconds: float = 1.0):
    database = store or DeploymentStore()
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
            execute_job(database, kind, record.deploy_id)
        except Exception as exc:
            LOG.error("Deployment %s/%s stopped (%s)", kind, record.deploy_id, type(exc).__name__)
            current = database.get(kind, record.deploy_id)
            if current and current.status == "queued" and not current.claimed_by:
                error = (str(exc) if isinstance(exc, HostKeyError) else
                         f"Deployment could not start ({type(exc).__name__}); inspect worker configuration and logs.")
                database.update(kind, record.deploy_id, status="failed", current_label="Could not start deployment",
                                error=error)
            time.sleep(idle_seconds)


def main():
    parser = argparse.ArgumentParser(description="Run a Factory Host deployment worker")
    parser.add_argument("--kind", choices=("dashboard", "resources", "docs"), required=True)
    args = parser.parse_args()
    run(args.kind)


if __name__ == "__main__":
    main()
