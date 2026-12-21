"""Accepted Core Factory Stack Deployments (ADR 0231).

A ``dashboard`` job becomes the rollback target only after its Core Factory Stack Acceptance Checklist passed. The
record keeps the requested commit, the configuration snapshot reference, the compatibility fingerprints of the
Factory Backend schema owner and of the Factory Dashboard source, the component identities, and the evidence the
skill supplied. Acceptance is never inferred from job status alone.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile

from sandbox.deployments._configuration import load_snapshot
from sandbox.deployments._runtime import DeploymentRuntime
from ._execution import bound_environment
from ._store import DeploymentStore, _now
from ._sqlite import connect

KIND = "dashboard"
CHECKLIST_ITEMS = ("deployment_readiness", "default_launch", "sandbox_access")
SCHEMA_OWNER = "sandboxes/sandbox/factory_db.py"
DASHBOARD_SOURCE = "dashboard"
MAX_EVIDENCE_BYTES = 65536
_UNTRACKED_DIRS = frozenset({"node_modules", ".next", ".turbo", "coverage"})


def require_dashboard(kind: str) -> str:
    if kind != KIND:
        raise ValueError("Only the dashboard kind (the Core Factory Stack) has an accepted deployment record.")
    return kind


def fingerprints(root: Path) -> dict[str, str]:
    """Compatibility fingerprints of one checkout: the factory.db schema owner and the Factory Dashboard source."""
    schema = hashlib.sha256((root / SCHEMA_OWNER).read_bytes()).hexdigest()
    digest = hashlib.sha256()
    for path in sorted((root / DASHBOARD_SOURCE).rglob("*")):
        relative = path.relative_to(root)
        if path.is_file() and not _UNTRACKED_DIRS.intersection(relative.parts):
            digest.update(relative.as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return {"schema": schema, "dashboard": digest.hexdigest()}


def _validate_evidence(evidence) -> None:
    if not isinstance(evidence, dict) or not str(evidence.get("run", "")).strip():
        raise ValueError("Acceptance evidence requires a non-empty run identifier.")
    checklist = evidence.get("checklist")
    if not isinstance(checklist, dict):
        raise ValueError("Acceptance evidence requires a checklist object.")
    missing = [item for item in CHECKLIST_ITEMS if checklist.get(item) != "passed"]
    if missing:
        raise ValueError("Only a passing Core Factory Stack Acceptance Checklist can be accepted; not passed: "
                         + ", ".join(missing) + ".")
    if len(json.dumps(evidence, sort_keys=True)) > MAX_EVIDENCE_BYTES:
        raise ValueError("Acceptance evidence exceeds 64 KiB; link the evidence instead of embedding it.")


def _accepted(row) -> dict | None:
    if row is None:
        return None
    data = {key: row[key] for key in row.keys()}
    data["commit"] = data.pop("commit_hash")
    data["components"] = json.loads(data["components"])
    data["evidence"] = json.loads(data["evidence"])
    return data


def accepted_target(store: DeploymentStore | None = None, kind: str = KIND) -> dict | None:
    """The most recent Accepted Core Factory Stack Deployment, or None when nothing has passed yet."""
    database = store or DeploymentStore()
    with connect(database.db_path) as db:
        row = db.execute("SELECT * FROM accepted_deployments WHERE kind=? ORDER BY id DESC LIMIT 1",
                         (require_dashboard(kind),)).fetchone()
    return _accepted(row)


def accept(kind: str, deploy_id: str, evidence: dict, *, store: DeploymentStore | None = None,
           runtime_factory=None) -> dict:
    """Record a ready deployment whose Core Factory Stack Acceptance Checklist passed."""
    require_dashboard(kind)
    database = store or DeploymentStore()
    record = database.get(kind, deploy_id)
    if record is None:
        raise KeyError(f"Deployment {kind}/{deploy_id} not found")
    if record.status != "ready" or record.recovery_required or not record.config_id:
        raise ValueError(f"Deployment {kind}/{deploy_id} is {record.status}; only a ready deployment with a "
                         "configuration snapshot can be accepted.")
    _validate_evidence(evidence)
    with bound_environment(load_snapshot(record.config_id), deploy_id):
        runtime = (runtime_factory or DeploymentRuntime)(lambda _line: None)
        with tempfile.TemporaryDirectory(prefix="factory-accept-") as tmp:
            current = fingerprints(runtime.checkout(Path(tmp) / "release", record.commit))
    components = json.dumps({"artifacts": record.get("artifacts", []),
                             "component_outcomes": record.get("component_outcomes", [])}, sort_keys=True, default=str)
    with connect(database.db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        cursor = db.execute(
            "INSERT INTO accepted_deployments (kind,deploy_id,commit_hash,config_id,schema_fingerprint,"
            "dashboard_fingerprint,components,evidence,accepted_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (kind, deploy_id, record.commit, record.config_id, current["schema"], current["dashboard"],
             components, json.dumps(evidence, sort_keys=True), _now()),
        )
        accepted_id = cursor.lastrowid
        db.commit()
    with connect(database.db_path) as db:
        return _accepted(db.execute("SELECT * FROM accepted_deployments WHERE id=?", (accepted_id,)).fetchone())
