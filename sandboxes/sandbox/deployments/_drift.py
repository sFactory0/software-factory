"""Fail-closed check: the recorded Core Factory Stack revision must match the running Factory Backend (ADR 0215, 0233).

Runs before any Factory Host change. It only refuses; it never records or rewrites a deployment record.
"""

from __future__ import annotations

LIVE_STATUSES = frozenset({"ready", "partial"})


class RevisionRefused(RuntimeError):
    """A rollout refused before any Factory Host change: the running revision is unreadable or disagrees."""


def _field(item, name: str):
    return item.get(name) if isinstance(item, dict) else getattr(item, name, None)


def live_backend_commit(job) -> str | None:
    """The Factory Backend commit a finished job left running, or None when its record does not name one."""
    if job.recovery_outcome in {"restored", "failed"}:
        return job.previous_commit  # an operator verified that the earlier revision is the one running
    if job.dashboard_only:
        # A dashboard-only run keeps the backend it verified and records that commit as previous_commit; legacy
        # records have no previous_commit here, so they name their record commit.
        return job.previous_commit or job.commit
    outcomes = [item for item in (job.component_outcomes or []) if _field(item, "component") == "factory-backend"]
    if not outcomes:
        return None
    if _field(outcomes[-1], "action") == "unchanged":
        return job.previous_commit  # an unchanged backend keeps running the commit it was already on
    return job.commit


def _leaves_backend_running(job) -> bool:
    """Ready and partial jobs leave their backend running. A failed job does when it verified that backend and no
    rollback replaced it. A rolled-back candidate runs the accepted commit, and a rollback-waiting candidate's
    checkpoint names that accepted commit rather than its own."""
    if job.status in LIVE_STATUSES:
        return True
    if job.status != "failed" or not job.backend_verified or job.recovery_outcome == "rolled_back":
        return False
    checkpoint = job.waiting_checkpoint
    return checkpoint is None or _field(checkpoint, "commit") == job.commit


def recorded_deployment(store, deploy_id: str):
    """(deploy ID, live commit) of the newest earlier Core Factory Stack job that left a backend running, or None."""
    earlier = []
    for job in store.list_jobs("dashboard"):
        if job.deploy_id == deploy_id:
            break
        earlier.append(job)
    for job in reversed(earlier):
        if _leaves_backend_running(job):
            return job.deploy_id, live_backend_commit(job)
    return None


def require_running_revision(store, deploy_id: str, running: str) -> None:
    """Raises RevisionRefused unless the running Factory Backend is the revision the record treats as current."""
    recorded = recorded_deployment(store, deploy_id)
    if recorded is None:
        return
    recorded_id, recorded_commit = recorded
    if recorded_commit is None:
        raise RevisionRefused(
            f"Refused before any Factory Host change: recorded deployment {recorded_id} does not name the Factory "
            f"Backend commit it left running, so the running revision {running} cannot be confirmed. Reconcile "
            f"that record, then resubmit {deploy_id}."
        )
    if recorded_commit != running:
        raise RevisionRefused(
            f"Refused before any Factory Host change: recorded deployment {recorded_id} treats {recorded_commit} as "
            f"current, but the running Factory Backend reports {running}. Reconcile the record or the running "
            f"build, then resubmit {deploy_id}."
        )
