import pytest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
from pathlib import Path
import zipfile

from sandbox.deployment_host import DeploymentStore, SnapshotStore, export_archive, import_archive


def test_queue_claim_persists_and_conflicts(tmp_path):
    store = DeploymentStore(root_dir=tmp_path)
    store.set_submissions(True)
    store.set_enabled(True)
    rec = store.enqueue("dashboard", commit="abc", config_id="factory-config-" + "a" * 40)
    assert rec.deploy_id.startswith("dash-")
    assert store.claim("dashboard", rec.deploy_id, "worker-1")
    assert not store.claim("dashboard", rec.deploy_id, "worker-2")
    with pytest.raises(RuntimeError):
        store.enqueue("resources")
    assert DeploymentStore(root_dir=tmp_path).get("dashboard", rec.deploy_id).claimed_by == "worker-1"


def test_snapshot_integrity_and_archive_roundtrip(tmp_path):
    snapshots = SnapshotStore(tmp_path / "snapshots")
    identity = snapshots.put({"TOKEN": "private"})
    store = DeploymentStore(root_dir=tmp_path / "source")
    store.set_submissions(True)
    store.set_enabled(True)
    job = store.enqueue("docs", config_id=identity)
    store.update("docs", job.deploy_id, status="ready", logs=["finished"])
    archive = tmp_path / "state.zip"
    export_archive(store, snapshots, archive)

    restored_snapshots = SnapshotStore(tmp_path / "restored-snapshots")
    restored = DeploymentStore(root_dir=tmp_path / "restored")
    assert import_archive(restored, restored_snapshots, archive) == 1
    assert import_archive(restored, restored_snapshots, archive) == 1
    assert restored.get("docs", job.deploy_id).status == "ready"
    assert restored_snapshots.get(identity) == {"TOKEN": "private"}


def test_export_includes_active_snapshot_and_import_stays_disabled(tmp_path):
    snapshots = SnapshotStore(tmp_path / "snapshots")
    identity = snapshots.put({"TOKEN": "active"})
    store = DeploymentStore(root_dir=tmp_path / "source")
    store.activate_config(identity)
    store.set_enabled(True)
    store.set_submissions(True)
    archive = tmp_path / "active.zip"
    export_archive(store, snapshots, archive)
    restored_snapshots = SnapshotStore(tmp_path / "restored-snapshots")
    restored = DeploymentStore(root_dir=tmp_path / "restored")
    assert import_archive(restored, restored_snapshots, archive) == 0
    assert restored.control_status()["active_config"] == identity
    assert not restored.control_status()["enabled"]
    assert not restored.control_status()["submissions"]
    assert restored_snapshots.get(identity) == {"TOKEN": "active"}


def test_legacy_manifest_defaults_and_historical_claims_import_idempotently(tmp_path):
    snapshots = SnapshotStore(tmp_path / "snapshots")
    identity = snapshots.put({"TOKEN": "historical"})
    source = DeploymentStore(root_dir=tmp_path / "source")
    source.set_submissions(True)
    job = source.enqueue("docs", config_id=identity)
    source.update("docs", job.deploy_id, status="ready", commit="b" * 40)
    modern = tmp_path / "modern.zip"
    export_archive(source, snapshots, modern)

    legacy = tmp_path / "legacy.zip"
    with zipfile.ZipFile(modern) as before, zipfile.ZipFile(legacy, "w") as after:
        manifest = json.loads(before.read("manifest.json"))
        record = manifest["jobs"][0]["record"]
        for field in ("kind", "config_id", "config_secret", "claimed_by", "recovery_required", "recovery_command"):
            record.pop(field, None)
        manifest["control"] = {"enabled": False, "submissions_enabled": False}
        manifest["legacy_admission"] = {"owner": None, "active": {}, "claims": {job.deploy_id: "old-worker"}}
        after.writestr("manifest.json", json.dumps(manifest))
        for name in before.namelist():
            if name != "manifest.json":
                after.writestr(name, before.read(name))

    destination = DeploymentStore(root_dir=tmp_path / "destination")
    dest_snapshots = SnapshotStore(tmp_path / "dest-snapshots")
    assert import_archive(destination, dest_snapshots, legacy) == 1
    assert import_archive(destination, dest_snapshots, legacy) == 1
    restored = destination.get("docs", job.deploy_id)
    assert restored.config_id is None
    assert restored.config_secret is None
    assert restored.commit_short is None
    assert not restored.claimed_by


def test_worker_heartbeats_report_liveness_and_fresh_disk_space(tmp_path):
    store = DeploymentStore(root_dir=tmp_path)
    assert {kind: item["alive"] for kind, item in store.worker_status().items()} == {
        "dashboard": False, "resources": False, "docs": False, "staging": False,
    }

    store.heartbeat("dashboard", "pid-1", free_bytes=12 * 1024**3)

    fresh = store.worker_status()
    assert fresh["dashboard"]["alive"] is True
    assert fresh["dashboard"]["free_bytes"] == 12 * 1024**3
    assert fresh["resources"]["alive"] is False
    seen = datetime.fromisoformat(fresh["dashboard"]["last_seen"])
    stale = store.worker_status(stale_after=5, now=seen + timedelta(seconds=6))
    assert stale["dashboard"]["alive"] is False


def test_interrupted_job_requires_explicit_recovery(tmp_path):
    store = DeploymentStore(root_dir=tmp_path)
    store.set_submissions(True)
    store.set_enabled(True)
    job = store.enqueue("docs")
    assert store.claim("docs", job.deploy_id, "worker")
    assert store.mark_interrupted(["docs"]) == 1
    interrupted = store.get("docs", job.deploy_id)
    assert interrupted.recovery_required
    assert interrupted.recovery_command == f"modal-sandbox deployment recover docs {job.deploy_id} --outcome <verified-outcome>"
    store.close_admission(job.deploy_id)
    store.resolve_recovery("docs", job.deploy_id, "finalized", release_admission=True, status="ready")
    assert not store.get("docs", job.deploy_id).recovery_required
    assert store.admission_status()["owner"] is None


def test_append_logs_are_bounded_and_records_keep_model_defaults(tmp_path):
    store = DeploymentStore(root_dir=tmp_path)
    store.set_submissions(True)
    job = store.enqueue("docs")
    updated = store.jobs("docs").update(job.deploy_id, append_logs=[f"line {i}" for i in range(250)])
    assert len(updated.logs) == 200
    assert updated.logs[0] == "line 50"
    assert updated.commit_short is None and updated.target_url is None
    with pytest.raises(ValueError):
        store.jobs("docs").update(job.deploy_id, status="partial")
    with pytest.raises(ValueError):
        store.jobs("docs").update(job.deploy_id, made_up_field=True)


def test_target_and_recovery_conflicts_cover_all_kinds(tmp_path):
    store = DeploymentStore(root_dir=tmp_path)
    store.set_submissions(True)
    store.set_enabled(True)
    docs = store.enqueue("docs")
    with pytest.raises(RuntimeError, match="still queued"):
        store.enqueue("docs")
    store.update("docs", docs.deploy_id, status="failed")
    dashboard = store.enqueue("dashboard")
    store.update("dashboard", dashboard.deploy_id, status="failed", recovery_required=True)
    with pytest.raises(RuntimeError, match="requires recovery"):
        store.enqueue("resources")
    with pytest.raises(RuntimeError, match="requires recovery"):
        store.enqueue("dashboard")


def test_competing_claims_are_serialized(tmp_path):
    store = DeploymentStore(root_dir=tmp_path)
    store.set_submissions(True)
    store.set_enabled(True)
    job = store.enqueue("docs")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda owner: store.claim("docs", job.deploy_id, owner), ("a", "b")))
    assert sorted(results) == [False, True]


def test_existing_docs_pipeline_runs_against_host_store(tmp_path, monkeypatch):
    from sandbox import docs_deploy

    store = DeploymentStore(root_dir=tmp_path)
    store.set_submissions(True)
    job = store.enqueue("docs")
    monkeypatch.setenv("GH_ORG_NAME", "factory")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "account")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "token")
    monkeypatch.setenv("APPS_BASE_DOMAIN", "example.test")
    monkeypatch.setattr(docs_deploy, "resolve_gh_token", lambda: "gh-token")
    monkeypatch.setattr(docs_deploy, "resolve_apps_base_domain", lambda *_a, **_k: "example.test")
    monkeypatch.setattr(docs_deploy, "read_full_head_commit", lambda _repo, _short: "a" * 40)
    result = docs_deploy.execute_docs_deploy(
        job.deploy_id,
        store=store,
        clone_fn=lambda destination, **_kw: "abcdef0",
        build_fn=lambda *_a, **_kw: Path(tmp_path),
        publish_fn=lambda *_a, **_kw: None,
    )
    assert result.status == "ready"
    assert result.commit_short == "abcdef0"
    assert any("deployed" in line for line in result.logs)
