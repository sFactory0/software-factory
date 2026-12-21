"""Rolls the Factory back to the Accepted Core Factory Stack Deployment after a release regression (ADR 0231).

Git history is never rewritten, so bug-fix commits stay in main. Only the Factory Backend artifacts return to the
accepted revision, with its accepted configuration snapshot, and the Vercel Factory Dashboard is re-released only
when the candidate changed it. Persistent data is kept and no backup is restored. Every refusal happens before any
host change, and a failed restore records recovery required instead of guessing a state.
"""

from __future__ import annotations

from pathlib import Path
import tempfile

from sandbox.deployments._configuration import load_snapshot
from sandbox.deployments._progress import WaitingForProvider
from sandbox.deployments._runtime import DeploymentRuntime
from ._acceptance import accepted_target, fingerprints, require_dashboard
from ._execution import bound_environment
from ._locks import remote_target_lock, target_lock
from ._recovery import _wait_dashboard
from ._store import DeploymentStore


class RollbackRefused(RuntimeError):
    """Raised before any host mutation; the candidate keeps serving."""


def _recovery_command(kind: str, candidate_id: str) -> str:
    return f"modal-sandbox deployment recover {kind} {candidate_id} --outcome <verified outcome>"


def rollback(kind: str, candidate_id: str, *, store: DeploymentStore | None = None, runtime_factory=None) -> dict:
    require_dashboard(kind)
    database = store or DeploymentStore()
    candidate = database.get(kind, candidate_id)
    if candidate is None:
        raise KeyError(f"Deployment {kind}/{candidate_id} not found")
    accepted = accepted_target(database, kind)
    if accepted is None:
        raise RollbackRefused("No Accepted Core Factory Stack Deployment is recorded; recovery required.")
    if accepted["deploy_id"] == candidate_id:
        raise RollbackRefused("The candidate is the accepted deployment; there is no earlier release to restore.")
    if candidate.status not in {"ready", "failed", "partial"}:
        raise RollbackRefused(f"Candidate {candidate_id} is {candidate.status}; only a completed candidate can be "
                              "rolled back.")
    values = load_snapshot(accepted["config_id"])
    make_runtime = runtime_factory or DeploymentRuntime
    with bound_environment(values, candidate_id), target_lock(kind, blocking=False), remote_target_lock(kind, values):
        runtime = make_runtime(lambda _line: None)
        owner = runtime.maintenance_status().get("owner")
        if owner not in (None, candidate_id):
            raise RollbackRefused("Another deployment owns Factory Backend maintenance.")
        with tempfile.TemporaryDirectory(prefix="factory-rollback-") as tmp:
            accepted_root = runtime.checkout(Path(tmp) / "accepted", accepted["commit"])
            candidate_root = runtime.checkout(Path(tmp) / "candidate", candidate.commit)
            if fingerprints(accepted_root)["schema"] != accepted["schema_fingerprint"]:
                raise RollbackRefused("The accepted commit no longer matches its recorded schema fingerprint; "
                                      "recovery required.")
            candidate_prints = fingerprints(candidate_root)
            if candidate_prints["schema"] != accepted["schema_fingerprint"]:
                raise RollbackRefused("The candidate changed the Factory Backend schema after acceptance; "
                                      "compatibility is uncertain, so recovery required.")
            dashboard_changed = (candidate_prints["dashboard"] != accepted["dashboard_fingerprint"]
                                 or candidate.config_id != accepted["config_id"])
            try:
                runtime.close_maintenance(candidate_id)
                runtime.stop_backend()
                runtime.deploy_backend(accepted_root, accepted["config_id"])
                runtime.verify_backend(accepted["commit"])
                if dashboard_changed:
                    runtime.release_vercel_dashboards(accepted["commit"], kinds=["dashboard"])
                _wait_dashboard(values, accepted["commit"], runtime=runtime)
            except WaitingForProvider as waiting:
                if runtime.maintenance_status().get("owner") == candidate_id:
                    runtime.open_maintenance(candidate_id)
                checkpoint = waiting.checkpoint.touched(backend_verified=True, host_verified=True)
                database.update(kind, candidate_id, status="waiting", waiting_checkpoint=checkpoint.model_dump(),
                                append_logs=[f"Rollback to accepted deployment {accepted['deploy_id']} is waiting "
                                             f"on the provider: {waiting}"])
                return {"kind": kind, "candidate": candidate_id, "restored": accepted["deploy_id"],
                        "commit": accepted["commit"], "status": "waiting"}
            except Exception as exc:
                database.update(kind, candidate_id, recovery_required=True,
                                recovery_command=_recovery_command(kind, candidate_id), error=str(exc),
                                append_logs=[f"Rollback to accepted deployment {accepted['deploy_id']} failed: {exc}"])
                raise
            runtime.open_maintenance(candidate_id)
    database.update(kind, candidate_id, status="failed", recovery_outcome="rolled_back",
                    error=f"Rolled back to accepted deployment {accepted['deploy_id']} at {accepted['commit']}.",
                    append_logs=[f"Rolled back to accepted deployment {accepted['deploy_id']} at "
                                 f"{accepted['commit']}; the restored deployment is verified."])
    return {"kind": kind, "candidate": candidate_id, "restored": accepted["deploy_id"],
            "commit": accepted["commit"], "status": "rolled_back"}
