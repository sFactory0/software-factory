"""The durable coordinator handoff of one Deploy Factory Dashboard job (ADR 0215).

The handoff record sits in the control table under one key, so it survives a restart of either container. While it
exists, claims are paused and the job waits in the queue for the pinned Deployment Backend revision to be installed
and verified. Only that revision may complete the handoff, and only the requesting job can fail it.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json

from sandbox.deployments._coordinator import running_fingerprint, running_revision

HANDOFF_KEY = "coordinator_handoff"
TERMINAL_STATUSES = frozenset({"ready", "failed", "partial"})


class HandoffError(RuntimeError):
    """The handoff cannot move forward from the state the Factory Host is in."""


def pending(store) -> dict | None:
    raw = store.read_control(HANDOFF_KEY)
    return json.loads(raw) if raw else None


def request(store, *, kind: str, job_id: str, commit: str, from_revision: str,
            fingerprint: str | None = None) -> dict:
    """Pauses claims and records which job waits for which Deployment Backend revision."""
    if pending(store) is not None:
        raise HandoffError("A Deployment Backend handoff is already in progress.")
    record = {"kind": kind, "job": job_id, "commit": commit, "from": from_revision,
              "requested_at": datetime.now(timezone.utc).isoformat()}
    if fingerprint:
        record["fingerprint"] = fingerprint
    store.write_control(HANDOFF_KEY, json.dumps(record, sort_keys=True))
    store.set_enabled(False)
    return record


def complete(store, *, job_id: str, commit: str, fingerprint: str | None = None) -> dict:
    """Run by the installed revision once it is healthy: the waiting job may now run (ADR 0215, decision 3)."""
    record = pending(store)
    if record is None or record["job"] != job_id or record["commit"] != commit:
        raise HandoffError(f"No handoff for job {job_id} at {commit[:12]} is pending.")
    if running_revision() != commit:
        raise HandoffError(f"This Deployment Backend runs {running_revision()[:12]}, not {commit[:12]}.")
    expected_fp = record.get("fingerprint")
    if expected_fp:
        actual_fp = fingerprint or running_fingerprint()
        if actual_fp != expected_fp:
            raise HandoffError(f"This Deployment Backend fingerprint is {actual_fp[:12]}, not {expected_fp[:12]}.")
    store.write_control(HANDOFF_KEY, "")
    store.set_enabled(True)
    return record


def fail(store, *, reason: str, keep_paused: bool = False) -> dict | None:
    """Fails the requesting job and resumes claims, unless the Factory Host still needs an operator."""
    record = pending(store)
    if record is None:
        return None
    store.update(record["kind"], record["job"], status="failed", current_label="Deployment Backend upgrade failed",
                 error=reason, claimed_by=None)
    store.write_control(HANDOFF_KEY, "")
    store.set_enabled(not keep_paused)
    return record


def clear(store, *, reason: str = "cleared by the operator") -> dict | None:
    """Operator recovery for a handoff that cannot finish on its own (ADR 0215, decision 10)."""
    return fail(store, reason=f"Handoff {reason}.")


def blocker(store, *, reservations=()) -> str | None:
    """Why the Factory Host cannot be upgraded yet, or None when nothing is running (ADR 0215, decision 4)."""
    for job in store.list_jobs():
        if job.recovery_required:
            return f"{job.kind} {job.deploy_id} needs recovery first"
        if job.claimed_by and job.status not in TERMINAL_STATUSES:
            return f"{job.kind} {job.deploy_id} is {job.status}"
    owner = store.admission_status()["owner"]
    if owner:
        return f"maintenance is owned by deployment {owner}"
    if reservations:
        return "a host reservation is held: " + ", ".join(str(item.get("purpose") or item.get("scope")) for item in reservations)
    return None
