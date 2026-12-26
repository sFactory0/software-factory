"""Durable queue, job history, claims and maintenance admission for host deployments."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import uuid
from typing import Any

from sandbox.deployments._kinds import DEPLOY_KINDS, conflicting_kinds, kind as declared_kind
from sandbox.deployments._progress import WaitingCheckpoint
from ._jobs import HostJobs
from ._sqlite import database_path, initialize, connect
from ._models import MODELS

MAX_DEPLOY_LOG_LINES = 200

KINDS = {kind.name: kind.prefix for kind in DEPLOY_KINDS}
TERMINAL = {"ready", "failed", "partial"}
RESTING = TERMINAL | {"waiting"}
REFRESH_ACTIONS = {"build", "deployment"}


class DeploymentRecord(dict):
    """JSON-friendly record with attribute access for existing callers."""
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def model_dump(self):
        return dict(self)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ran_backend_step(payload: dict) -> bool:
    """A waiting job that verified or replaced the Factory Backend leaves that backend running (ADR 0215)."""
    return bool(payload.get("backend_verified")) or any(
        item.get("component") == "factory-backend" for item in payload.get("component_outcomes") or []
    )


class DeploymentStore:
    def __init__(self, root_dir: str | Path | None = None, db_path: str | Path | None = None):
        self.db_path = database_path(root_dir, db_path)
        initialize(self.db_path)

    def _record(self, row: sqlite3.Row | None):
        if row is None:
            return None
        data = json.loads(row["payload"])
        data.update(kind=row["kind"], deploy_id=row["id"], status=row["status"],
                    created_at=row["created_at"], updated_at=row["updated_at"],
                    config_id=row["config_id"], commit=row["commit_hash"],
                    recovery_required=bool(row["recovery_required"]),
                    recovery_command=row["recovery_command"], claimed_by=row["claimed_by"])
        data.setdefault("config_secret", row["config_id"])
        model = MODELS[row["kind"]].model_validate(data)
        return DeploymentRecord(model.model_dump())

    def enqueue(self, kind: str, commit: str | None = None, config_id: str | None = None, *,
                supersede: bool = False) -> DeploymentRecord:
        if kind not in KINDS:
            raise ValueError(f"Unknown deployment kind: {kind}")
        now, identity = _now(), f"{KINDS[kind]}-{uuid.uuid4().hex[:12]}"
        with connect(self.db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            controls = dict(db.execute("SELECT key,value FROM control").fetchall())
            if controls.get("submissions") != "true":
                db.rollback()
                raise RuntimeError("Deployment submissions are paused.")
            config_id = config_id or controls.get("active_config") or None
            owner = db.execute("SELECT owner FROM admission WHERE singleton=1").fetchone()[0]
            if owner and (kind != "docs" or owner == "deployment-backend-upgrade"):
                db.rollback()
                raise RuntimeError(f"Maintenance is owned by deployment {owner}.")
            conflicts = conflicting_kinds(kind)
            marks = ",".join("?" for _ in conflicts)
            blocked = db.execute(
                f"SELECT id,status,recovery_required FROM jobs WHERE kind IN ({marks}) "
                "AND (status NOT IN ('ready','failed','partial','waiting') OR recovery_required=1) LIMIT 1",
                conflicts,
            ).fetchone()
            if blocked:
                db.rollback()
                reason = "requires recovery" if blocked["recovery_required"] else f"is still {blocked['status']}"
                raise RuntimeError(f"Deployment '{blocked['id']}' {reason}; resolve it before starting another deployment.")
            waiting = db.execute(
                "SELECT id,payload,recovery_required FROM jobs WHERE kind=? AND status='waiting' "
                "ORDER BY created_at DESC,id DESC LIMIT 1",
                (kind,),
            ).fetchone()
            if waiting:
                if waiting["recovery_required"] or not supersede:
                    db.rollback()
                    raise RuntimeError(
                        f"Deployment '{waiting['id']}' is waiting for provider readiness; "
                        "use Refresh build status or Refresh deployment status, or explicitly supersede it."
                    )
                old_payload = json.loads(waiting["payload"])
                if _ran_backend_step(old_payload):
                    db.rollback()
                    raise RuntimeError(
                        f"Deployment '{waiting['id']}' already ran a Factory Backend step, so superseding it would leave "
                        "that backend running unrecorded; use Refresh build status or Refresh deployment status, "
                        "or Retry it if it ends partial."
                    )
                old_payload.update(
                    error=f"Superseded by {identity}.", current_label="Superseded by newer deployment",
                    updated_at=now, claimed_by=None, recovery_required=False, recovery_command=None,
                )
                db.execute(
                    "UPDATE jobs SET status='failed',claimed_by=NULL,recovery_required=0,recovery_command=NULL,"
                    "updated_at=?,payload=? WHERE kind=? AND id=?",
                    (now, json.dumps(old_payload), kind, waiting["id"]),
                )
            payload: dict[str, Any] = {"current_label": f"Queued {kind} deployment", "logs": [], "error": None}
            if kind == "dashboard":
                payload.update(target="apex", backend_verified=False, dashboard_only=False,
                               previous_commit=None, previous_config_secret=None, retry_of=None,
                               control_plane_url=None, target_url=None)
            if kind == "docs":
                payload.update(project_name=None, branch=None, target_url=None)
            payload.update(commit_short=commit[:7] if commit else None, target_url=None, config_secret=config_id)
            payload.update(commit=commit)
            db.execute("INSERT INTO jobs(kind,id,status,created_at,updated_at,config_id,commit_hash,payload) VALUES(?,?, 'queued',?,?,?,?,?)",
                       (kind, identity, now, now, config_id, commit, json.dumps(payload)))
            db.commit()
        return self.get(kind, identity)

    def get(self, kind: str, deploy_id: str):
        with connect(self.db_path) as db:
            return self._record(db.execute("SELECT * FROM jobs WHERE kind=? AND id=?", (kind, deploy_id)).fetchone())

    def get_latest(self, kind: str):
        with connect(self.db_path) as db:
            return self._record(db.execute("SELECT * FROM jobs WHERE kind=? ORDER BY created_at DESC,id DESC LIMIT 1", (kind,)).fetchone())

    def list_jobs(self, kind: str | None = None):
        with connect(self.db_path) as db:
            query, args = ("SELECT * FROM jobs ORDER BY created_at,id", ()) if kind is None else ("SELECT * FROM jobs WHERE kind=? ORDER BY created_at,id", (kind,))
            return [self._record(row) for row in db.execute(query, args)]

    def update(self, kind: str, deploy_id: str, **fields):
        with connect(self.db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM jobs WHERE kind=? AND id=?", (kind, deploy_id)).fetchone()
            if row is None:
                db.rollback()
                return None
            payload = json.loads(row["payload"])
            special = {k: fields.pop(k) for k in list(fields) if k in {"status", "commit", "config_id", "recovery_required", "recovery_command", "claimed_by"}}
            append_logs = fields.pop("append_logs", None)
            logs = fields.pop("logs", None)
            payload.update(fields)
            if logs is not None:
                payload["logs"] = list(logs)[-MAX_DEPLOY_LOG_LINES:]
            if append_logs:
                payload["logs"] = (payload.get("logs", []) + list(append_logs))[-MAX_DEPLOY_LOG_LINES:]
            status = special.get("status", row["status"])
            commit = special.get("commit", row["commit_hash"])
            config_id = special.get("config_id", row["config_id"])
            recovery = int(special.get("recovery_required", row["recovery_required"]))
            command = special.get("recovery_command", row["recovery_command"])
            claimed_by = special.get("claimed_by", row["claimed_by"])
            if status == "waiting":
                claimed_by = None
            now = _now()
            payload.update(commit=commit, updated_at=now)
            if "config_secret" in payload and not special.get("config_id"):
                config_id = payload["config_secret"]
            payload.update(config_secret=config_id)
            candidate = dict(payload, kind=kind, deploy_id=deploy_id, status=status,
                             created_at=row["created_at"], updated_at=now, config_id=config_id,
                             claimed_by=claimed_by, recovery_required=bool(recovery), recovery_command=command)
            normalized = MODELS[kind].model_validate(candidate).model_dump()
            for key in ("kind", "deploy_id", "status", "created_at", "updated_at", "config_id", "commit",
                        "claimed_by", "recovery_required", "recovery_command"):
                normalized.pop(key, None)
            payload = normalized
            db.execute("UPDATE jobs SET status=?,commit_hash=?,config_id=?,claimed_by=?,recovery_required=?,recovery_command=?,updated_at=?,payload=? WHERE kind=? AND id=?",
                       (status, commit, config_id, claimed_by, recovery, command, now, json.dumps(payload), kind, deploy_id))
            db.commit()
        return self.get(kind, deploy_id)

    def next_queued(self, kind: str):
        with connect(self.db_path) as db:
            row = db.execute("SELECT * FROM jobs WHERE kind=? AND status='queued' AND claimed_by IS NULL ORDER BY created_at,id LIMIT 1", (kind,)).fetchone()
            return self._record(row)

    def claim(self, kind: str, deploy_id: str, owner: str) -> bool:
        with connect(self.db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status,claimed_by,recovery_required FROM jobs WHERE kind=? AND id=?", (kind, deploy_id)).fetchone()
            if not row or row["status"] != "queued" or row["claimed_by"] or row["recovery_required"]:
                db.rollback()
                return False
            enabled = db.execute("SELECT value FROM control WHERE key='enabled'").fetchone()[0]
            if enabled != "true":
                db.rollback()
                return False
            conflicts = conflicting_kinds(kind)
            marks = ",".join("?" for _ in conflicts)
            busy = db.execute(
                f"SELECT 1 FROM jobs WHERE kind IN ({marks}) AND id<>? AND ("
                "recovery_required=1 OR status NOT IN ('ready','failed','partial','waiting') "
                "OR (kind=? AND status='waiting')) LIMIT 1",
                (*conflicts, deploy_id, kind),
            ).fetchone()
            if busy:
                db.rollback()
                return False
            db.execute("UPDATE jobs SET claimed_by=?,status='cloning',updated_at=? WHERE kind=? AND id=?", (owner, _now(), kind, deploy_id))
            db.commit()
            return True

    def resolve_recovery(self, kind: str, deploy_id: str, outcome: str, *, release_admission: bool = False, **fields):
        """Record an operator-verified outcome and release the target for new work."""
        if outcome not in {"finalized", "restored", "failed"}:
            raise ValueError("Recovery outcome must be finalized, restored, or failed.")
        fields.update(recovery_required=False, recovery_command=None, recovery_outcome=outcome, claimed_by=None)
        if outcome == "failed": fields.setdefault("status", "failed")
        with connect(self.db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM jobs WHERE kind=? AND id=?", (kind, deploy_id)).fetchone()
            if row is None or not row["recovery_required"]:
                db.rollback()
                raise ValueError("Deployment does not require recovery.")
            if release_admission:
                owner = db.execute("SELECT owner FROM admission WHERE singleton=1").fetchone()[0]
                if owner not in (None, deploy_id):
                    db.rollback()
                    raise RuntimeError(f"Maintenance is owned by deployment {owner}.")
                db.execute("UPDATE admission SET owner=NULL WHERE singleton=1 AND owner=?", (deploy_id,))
            payload = json.loads(row["payload"])
            special = {key: fields.pop(key) for key in list(fields) if key in {"status", "commit", "config_id", "recovery_required", "recovery_command", "claimed_by"}}
            append_logs = fields.pop("append_logs", None)
            if append_logs:
                payload["logs"] = [*payload.get("logs", []), *append_logs][-200:]
            payload.update(fields)
            status = special.get("status", row["status"])
            commit = special.get("commit", row["commit_hash"])
            config_id = special.get("config_id", row["config_id"])
            claimed_by = special.get("claimed_by")
            recovery = int(bool(special.get("recovery_required", False)))
            command = special.get("recovery_command")
            now = _now()
            payload.update(commit=commit, config_secret=config_id, updated_at=now)
            candidate = dict(payload, kind=kind, deploy_id=deploy_id, status=status, created_at=row["created_at"],
                             updated_at=now, config_id=config_id, claimed_by=claimed_by,
                             recovery_required=bool(recovery), recovery_command=command, recovery_outcome=outcome)
            normalized = MODELS[kind].model_validate(candidate).model_dump()
            for key in ("kind", "deploy_id", "status", "created_at", "updated_at", "config_id", "commit",
                        "claimed_by", "recovery_required", "recovery_command"):
                normalized.pop(key, None)
            db.execute("UPDATE jobs SET status=?,commit_hash=?,config_id=?,claimed_by=?,recovery_required=?,recovery_command=?,updated_at=?,payload=? WHERE kind=? AND id=?",
                       (status, commit, config_id, claimed_by, recovery, command, now, json.dumps(normalized), kind, deploy_id))
            db.commit()
        return self.get(kind, deploy_id)

    def request_refresh(self, kind: str, deploy_id: str, action: str):
        """Queue one explicit provider Refresh continuation for a waiting job."""
        if action not in REFRESH_ACTIONS:
            raise ValueError("Refresh action must be build or deployment.")
        with connect(self.db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM jobs WHERE kind=? AND id=?", (kind, deploy_id)).fetchone()
            if row is None:
                db.rollback()
                raise KeyError(f"Deployment {kind}/{deploy_id} not found")
            if row["status"] != "waiting" or row["recovery_required"] or row["claimed_by"]:
                db.rollback()
                raise RuntimeError("Only a waiting deployment supports an explicit Refresh.")
            payload = json.loads(row["payload"])
            raw = payload.get("waiting_checkpoint")
            if not isinstance(raw, dict):
                db.rollback()
                raise RuntimeError("This waiting deployment has no saved checkpoint.")
            checkpoint = WaitingCheckpoint.model_validate(raw)
            if checkpoint.wait_kind != action:
                db.rollback()
                raise RuntimeError(
                    f"This deployment is waiting for {checkpoint.wait_kind} status, not {action} status."
                )
            now = _now()
            checkpoint = checkpoint.touched(refresh_requested_at=now, updated_at=now)
            payload["waiting_checkpoint"] = checkpoint.model_dump()
            payload["current_label"] = (
                "Refreshing build status" if action == "build" else "Refreshing deployment status"
            )
            payload["error"] = None
            payload["updated_at"] = now
            db.execute(
                "UPDATE jobs SET status='queued',claimed_by=NULL,updated_at=?,payload=? WHERE kind=? AND id=?",
                (now, json.dumps(payload), kind, deploy_id),
            )
            db.commit()
        return self.get(kind, deploy_id)

    def mark_interrupted(self, kinds=None):
        kinds = list(kinds or KINDS)
        placeholders = ",".join("?" for _ in kinds)
        with connect(self.db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                f"SELECT kind,id FROM jobs WHERE kind IN ({placeholders}) "
                "AND status NOT IN ('queued','waiting','ready','failed','partial')",
                kinds,
            ).fetchall()
            for row in rows:
                cmd = f"modal-sandbox deployment recover {row['kind']} {row['id']} --outcome <verified-outcome>"
                db.execute("UPDATE jobs SET recovery_required=1,recovery_command=?,claimed_by=NULL,updated_at=? WHERE kind=? AND id=?",
                           (cmd, _now(), row["kind"], row["id"]))
            db.commit()
            return len(rows)

    def heartbeat(self, kind: str, pid: str, *, free_bytes: int | None = None):
        """Records that one kind's worker process is alive and how much disk it can see."""
        with connect(self.db_path) as db:
            db.execute(
                "INSERT INTO workers(kind,pid,heartbeat_at,free_bytes) VALUES(?,?,?,?) "
                "ON CONFLICT(kind) DO UPDATE SET pid=excluded.pid,heartbeat_at=excluded.heartbeat_at,free_bytes=excluded.free_bytes",
                (kind, pid, _now(), free_bytes),
            )
            db.commit()

    def worker_status(self, *, stale_after: float = 30.0, now: datetime | None = None) -> dict[str, dict]:
        """Reports each kind's last heartbeat. A missing or stale heartbeat means the queue is stalled."""
        current = now or datetime.now(timezone.utc)
        with connect(self.db_path) as db:
            rows = {row["kind"]: row for row in db.execute("SELECT kind,pid,heartbeat_at,free_bytes FROM workers")}
        status = {}
        for kind in KINDS:
            row = rows.get(kind)
            if row is None:
                status[kind] = {"alive": False, "pid": None, "last_seen": None, "free_bytes": None}
                continue
            try:
                seen = datetime.fromisoformat(row["heartbeat_at"])
                alive = (current - seen).total_seconds() <= stale_after
            except ValueError:
                alive = False
            status[kind] = {
                "alive": alive,
                "pid": row["pid"],
                "last_seen": row["heartbeat_at"],
                "free_bytes": row["free_bytes"],
            }
        return status

    def control_status(self):
        with connect(self.db_path) as db:
            control = dict(db.execute("SELECT key,value FROM control").fetchall())
            owner = db.execute("SELECT owner FROM admission WHERE singleton=1").fetchone()[0]
        return {"enabled": control.get("enabled") == "true", "submissions": control.get("submissions") == "true",
                "active_config": control.get("active_config") or None, "maintenance_owner": owner}

    def _set_control(self, key: str, value: str):
        with connect(self.db_path) as db:
            db.execute("INSERT INTO control(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def set_enabled(self, enabled: bool): self._set_control("enabled", str(bool(enabled)).lower())
    def set_submissions(self, enabled: bool): self._set_control("submissions", str(bool(enabled)).lower())
    def activate_config(self, config_id: str): self._set_control("active_config", config_id)

    def read_control(self, key: str) -> str | None:
        with connect(self.db_path) as db:
            row = db.execute("SELECT value FROM control WHERE key=?", (key,)).fetchone()
        return (row[0] or None) if row else None

    def write_control(self, key: str, value: str) -> None:
        self._set_control(key, value)

    def close_admission(self, owner):
        with connect(self.db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT owner FROM admission WHERE singleton=1").fetchone()[0]
            if existing not in (None, owner):
                db.rollback()
                raise RuntimeError(f"Maintenance is owned by deployment {existing}.")
            db.execute("UPDATE admission SET owner=? WHERE singleton=1", (owner,))
            db.commit()
        return self.admission_status()

    def open_admission(self, owner):
        with connect(self.db_path) as db:
            cur = db.execute("UPDATE admission SET owner=NULL WHERE singleton=1 AND owner=?", (owner,))
            if not cur.rowcount:
                raise RuntimeError("Cannot release another deployment's maintenance window.")

    def admission_status(self):
        with connect(self.db_path) as db:
            return {"owner": db.execute("SELECT owner FROM admission WHERE singleton=1").fetchone()[0], "active": {}, "claims": {}}

    def jobs(self, name: str) -> HostJobs:
        """The create, get, latest, update, claim and fail_dispatch verbs of one deploy kind."""
        return HostJobs(self, declared_kind(name))

    def retry_dashboard(self, deploy_id):
        jobs = self.jobs("dashboard")
        old = jobs.get(deploy_id)
        latest = jobs.latest()
        if not old or old.status != "partial" or not old.backend_verified:
            raise ValueError("Only a partial deployment with a verified backend supports dashboard-only retry.")
        if latest.deploy_id != deploy_id: raise ValueError("A newer deployment superseded this retry.")
        new = jobs.create(control_plane_url=old.control_plane_url)
        # Starts unverified: backend-verify reads the live commit before any flag is set. The copied previous_* name
        # the live backend when the backend was unchanged, and the pipeline replaces them after each verify (ADR 0215 decision 13).
        return jobs.update(new.deploy_id, commit=old.commit, config_id=old.config_id,
            commit_short=old.commit_short, dashboard_only=True,
            config_secret=old.config_secret, retry_of=old.deploy_id,
            previous_commit=old.previous_commit, previous_config_secret=old.previous_config_secret,
            phase_timings=[p.model_dump() if hasattr(p, "model_dump") else dict(p) for p in old.phase_timings],
            component_outcomes=[o.model_dump() if hasattr(o, "model_dump") else dict(o) for o in old.component_outcomes],
            artifacts=[a.model_dump() if hasattr(a, "model_dump") else dict(a) for a in old.artifacts])
