"""Consistent deployment state archives, validation, age encryption and restore."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

from sandbox.deployments._kinds import DEPLOY_KINDS

PREFIXES = {kind.name: f"{kind.prefix}-" for kind in DEPLOY_KINDS}
KINDS = set(PREFIXES)
TERMINAL = {"ready", "failed", "partial"}
SECRET_FIELDS = {"config_secret", "previous_config_secret", "config_id"}


def _references(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in SECRET_FIELDS and isinstance(item, str) and item.startswith("factory-config-"):
                yield item
            yield from _references(item)
    elif isinstance(value, list):
        for item in value: yield from _references(item)


def export_archive(store, snapshots, path: str | Path):
    # The first SELECT pins a WAL read snapshot for all records and control metadata.
    with _database(store) as db:
        db.execute("BEGIN")
        jobs = [store._record(row).model_dump() for row in db.execute("SELECT * FROM jobs ORDER BY created_at,id")]
        control = dict(db.execute("SELECT key,value FROM control").fetchall())
        owner = db.execute("SELECT owner FROM admission WHERE singleton=1").fetchone()[0]
    refs = sorted({ref for job in jobs for ref in _references(job)})
    active_config = control.get("active_config") or None
    if active_config:
        refs = sorted(set(refs) | {active_config})
    snapshot_data = {identity: snapshots.get(identity) for identity in refs}
    manifest = {"schema_version": 1, "jobs": [{"kind": job["kind"], "record": job} for job in jobs],
                "control": {"enabled": control.get("enabled") == "true",
                            "submissions": control.get("submissions", "false") == "true",
                            "active_config": active_config},
                "admission": {"owner": owner, "active": {}, "claims": {}}}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, sort_keys=True, separators=(",", ":")))
        for identity, values in snapshot_data.items():
            archive.writestr(f"snapshots/{identity}.json", json.dumps(values, sort_keys=True, separators=(",", ":")))
    path.chmod(0o600)
    return path


def _read_archive(path: Path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if any(name.startswith("/") or ".." in Path(name).parts for name in names):
            raise ValueError("Archive contains an unsafe path.")
        if "manifest.json" not in names:
            raise ValueError("Archive has no manifest.json.")
        manifest = json.loads(archive.read("manifest.json"))
        snapshots = {}
        for name in names:
            if name.startswith("snapshots/") and name.endswith(".json"):
                identity = Path(name).stem
                snapshots[identity] = json.loads(archive.read(name))
    return manifest, snapshots


def import_archive(store, snapshots, path: str | Path):
    manifest, snapshot_values = _read_archive(Path(path))
    if manifest.get("schema_version") != 1 or not isinstance(manifest.get("jobs"), list):
        raise ValueError("Unsupported deployment archive format.")
    for identity, values in snapshot_values.items():
        actual = snapshots.put(values)
        if actual != identity:
            raise ValueError(f"Snapshot identity mismatch: {identity}")
    jobs = [item.get("record", item) for item in manifest["jobs"]]
    for index, item in enumerate(manifest["jobs"]):
        if isinstance(item, dict) and item.get("kind") in KINDS:
            jobs[index].setdefault("kind", item["kind"])
    seen = set()
    for job in jobs:
        kind, identity = job.get("kind"), job.get("deploy_id")
        if kind not in KINDS or not isinstance(identity, str) or not identity.startswith(PREFIXES[kind]):
            raise ValueError("Archive contains an invalid job identity or kind.")
        if (kind, identity) in seen: raise ValueError(f"Duplicate job: {identity}")
        seen.add((kind, identity))
        if not isinstance(job.get("status"), str) or not job.get("created_at") or not job.get("updated_at"):
            raise ValueError(f"Job {identity} is missing required history fields.")
        if job.get("recovery_required") or (job.get("status") not in TERMINAL and job.get("claimed_by")):
            raise ValueError(f"Job {identity} has unresolved execution ownership and requires reconciliation.")
        for ref in _references(job):
            if ref not in snapshot_values:
                raise ValueError(f"Missing configuration snapshot {ref} referenced by {identity}.")
            snapshots.get(ref)
        try:
            from ._models import MODELS
            job["config_id"] = job.get("config_id") or job.get("config_secret")
            normalized = MODELS[kind].model_validate(job).model_dump()
            job.clear()
            job.update(normalized)
        except Exception as exc:
            raise ValueError(f"Invalid deployment record {identity}: {exc}") from exc
    admission = manifest.get("admission", {})
    legacy_admission = manifest.get("legacy_admission", {})
    if admission.get("owner") or legacy_admission.get("owner"):
        raise ValueError("Archive has maintenance ownership; reconcile before import.")
    if admission.get("active") or legacy_admission.get("active"):
        raise ValueError("Archive has active activities; reconcile before import.")
    claims = {**(legacy_admission.get("claims") or {}), **(admission.get("claims") or {})}
    by_id = {job["deploy_id"]: job for job in jobs}
    for claimed_id in claims:
        claimed_job = by_id.get(claimed_id)
        if claimed_job is None or claimed_job["status"] not in TERMINAL:
            raise ValueError(f"Claimed deployment {claimed_id} requires reconciliation before import.")
    active_config = manifest.get("control", {}).get("active_config")
    if active_config:
        if active_config not in snapshot_values:
            raise ValueError(f"Missing active configuration snapshot {active_config}.")
        snapshots.get(active_config)
    status = store.control_status()
    if status["maintenance_owner"] or any(j["status"] not in TERMINAL | {"queued"} for j in store.list_jobs()):
        raise RuntimeError("Destination has active maintenance or nonterminal jobs; reconcile before import.")
    with _database(store) as db:
        db.execute("BEGIN IMMEDIATE")
        destination_owner = db.execute("SELECT owner FROM admission WHERE singleton=1").fetchone()[0]
        destination_active = db.execute("SELECT 1 FROM jobs WHERE status NOT IN ('queued','ready','failed','partial') LIMIT 1").fetchone()
        if destination_owner or destination_active:
            raise RuntimeError("Destination has active maintenance or nonterminal jobs; reconcile before import.")
        for job in jobs:
            kind, identity = job["kind"], job["deploy_id"]
            existing = store.get(kind, identity)
            canonical = dict(job)
            canonical.pop("claimed_by", None)
            if kind != "dashboard" and canonical.get("config_secret") is None:
                canonical.pop("config_secret", None)
            if existing:
                old = existing.model_dump()
                old.pop("claimed_by", None)
                if kind != "dashboard" and old.get("config_secret") is None:
                    old.pop("config_secret", None)
                if old != canonical:
                    db.rollback()
                    raise ValueError(f"Conflicting existing job {identity}.")
                continue
            payload = dict(job)
            for key in ("kind", "deploy_id", "status", "created_at", "updated_at", "config_id", "commit",
                        "recovery_required", "recovery_command", "claimed_by", "recovery_outcome"):
                payload.pop(key, None)
            payload.pop("config_secret", None) if job["kind"] != "dashboard" else None
            config_id = job.get("config_id") or job.get("config_secret")
            db.execute("INSERT INTO jobs(kind,id,status,created_at,updated_at,config_id,commit_hash,claimed_by,recovery_required,recovery_command,payload) VALUES(?,?,?,?,?,?,?,NULL,?,?,?)",
                       (kind, identity, job["status"], job["created_at"], job["updated_at"], config_id,
                        job.get("commit"), int(bool(job.get("recovery_required"))), job.get("recovery_command"),
                        json.dumps(payload)))
        control = manifest.get("control", {})
        if "submissions" not in control:
            control["submissions"] = control.get("submissions_enabled", False)
        for key in ("enabled", "submissions"):
            db.execute("INSERT INTO control(key,value) VALUES(?, 'false') ON CONFLICT(key) DO UPDATE SET value='false'", (key,))
        db.execute("INSERT INTO control(key,value) VALUES('active_config',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (active_config or "",))
        db.commit()
    return len(jobs)


def _database(store):
    from ._sqlite import connect
    return connect(store.db_path)


def create_backup(store, snapshots, path: str | Path, age_recipient: str | None = None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        archive = Path(directory) / "deployment-backup.zip"
        export_archive(store, snapshots, archive)
        if age_recipient:
            subprocess.run(["age", "-r", age_recipient, "-o", str(path), str(archive)], check=True)
        else:
            shutil.copyfile(archive, path)
            path.chmod(0o600)
    return path


def restore_backup(store, snapshots, path: str | Path, age_identity: str | None = None):
    path = Path(path)
    with tempfile.TemporaryDirectory() as directory:
        archive = Path(directory) / "deployment-backup.zip"
        if age_identity:
            subprocess.run(["age", "-d", "-i", age_identity, "-o", str(archive), str(path)], check=True)
        else:
            shutil.copyfile(path, archive)
        # Restore destinations stay non-executable even when the archive came from an enabled controller.
        manifest, _ = _read_archive(archive)
        manifest.setdefault("control", {})["enabled"] = False
        manifest["control"]["submissions"] = False
        disabled = Path(directory) / "restore.zip"
        with zipfile.ZipFile(archive) as source, zipfile.ZipFile(disabled, "w", zipfile.ZIP_DEFLATED) as dest:
            for name in source.namelist():
                dest.writestr(name, json.dumps(manifest, sort_keys=True, separators=(",", ":")) if name == "manifest.json" else source.read(name))
        return import_archive(store, snapshots, disabled)
