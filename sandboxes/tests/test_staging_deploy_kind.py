"""The `staging` Deploy Kind: slot conflicts, the one-time SQLite rebuild, the job executor, recovery and submission (ADR 0212)."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from sandbox import staging_deploy
from sandbox.deployment_host import _archive, _recovery, _server
from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments._kinds import DEPLOY_KINDS, conflicting_kinds
from sandbox.factory_reservations import DEPLOY_KIND_SCOPES

COMMIT = "e" * 40
NEXT = "f" * 40
DOCS = "d" * 40


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path))
    host_store = DeploymentStore(root_dir=tmp_path)
    host_store.set_submissions(True)
    host_store.set_enabled(True)
    return host_store


def _valid_config() -> dict[str, str]:
    return {
        "GH_TOKEN": "ghp_super_secret_token",
        "GH_ORG_NAME": "example",
        "WEB_UI_USERNAME": "operator",
        "WEB_UI_PASSWORD": "web-ui-password-secret",
        "RESOURCE_PLANE_SSH_HOST": "203.0.113.10",
        "RESOURCE_PLANE_SSH_PRIVATE_KEY": "-----BEGIN TEST KEY-----\nabc\n-----END TEST KEY-----",
        "APPS_BASE_DOMAIN": "apps.example.com",
    }


def _fake_checkout(dest: Path, _commit: str, _values: dict[str, str]) -> Path:
    dest.mkdir(parents=True)
    return dest


# --- Host slot and conflicts --------------------------------------------------------------------------------------


def test_staging_shares_the_vps_slot_with_live_and_resources_but_not_docs():
    assert conflicting_kinds("staging") == ("dashboard", "resources", "staging")
    assert conflicting_kinds("dashboard") == ("dashboard", "resources", "staging")
    assert conflicting_kinds("resources") == ("dashboard", "resources", "staging")
    assert conflicting_kinds("docs") == ("docs",)


def test_a_queued_live_deploy_blocks_a_staging_submission_and_the_reverse(store):
    live = store.enqueue("dashboard", commit=COMMIT)
    with pytest.raises(RuntimeError, match="is still queued"):
        store.enqueue("staging", commit=NEXT)
    store.jobs("dashboard").update(live.deploy_id, status="ready")

    staged = store.enqueue("staging", commit=NEXT)
    with pytest.raises(RuntimeError, match="is still queued"):
        store.enqueue("resources", commit=COMMIT)
    store.enqueue("docs", commit=DOCS)  # Factory Docs publishes to its own slot
    assert staged.deploy_id.startswith("stg-")


def test_staging_job_records_its_commit_and_testing_worker_option(store):
    job = store.enqueue("staging", commit=COMMIT, with_testing_worker=True)
    assert job.commit == COMMIT
    assert job.commit_short == COMMIT[:7]
    assert job.with_testing_worker is True
    assert store.get("staging", job.deploy_id).with_testing_worker is True


def test_a_claimed_resources_job_blocks_a_staging_submission(store):
    resources = store.enqueue("resources", commit=COMMIT)
    assert store.claim("resources", resources.deploy_id, "resources-worker") is True
    with pytest.raises(RuntimeError, match="is still cloning"):
        store.enqueue("staging", commit=NEXT)


# --- Schema -----------------------------------------------------------------------------------------------------

LEGACY_SCHEMA = """
CREATE TABLE jobs (
  kind TEXT NOT NULL CHECK(kind IN ('dashboard','resources','docs')),
  id TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  config_id TEXT,
  commit_hash TEXT,
  claimed_by TEXT,
  recovery_required INTEGER NOT NULL DEFAULT 0,
  recovery_command TEXT,
  payload TEXT NOT NULL,
  PRIMARY KEY(kind,id)
);
CREATE INDEX jobs_queue ON jobs(kind,status,created_at);
CREATE TABLE control (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE admission (singleton INTEGER PRIMARY KEY CHECK(singleton=1), owner TEXT);
INSERT INTO admission(singleton,owner) VALUES(1,NULL);
CREATE TABLE workers (
  kind TEXT PRIMARY KEY CHECK(kind IN ('dashboard','resources','docs')),
  pid TEXT NOT NULL,
  heartbeat_at TEXT NOT NULL,
  free_bytes INTEGER
);
"""


def test_a_database_with_the_legacy_kind_check_is_rebuilt_once_and_keeps_its_history(tmp_path):
    path = tmp_path / "deployment.sqlite3"
    legacy = sqlite3.connect(path)
    legacy.executescript(LEGACY_SCHEMA)
    payload = (
        '{"current_label": "Queued docs deployment", "logs": [], "error": null, "project_name": null, '
        '"branch": null, "target_url": null, "commit_short": null, "config_secret": null, "commit": "%s"}' % DOCS
    )
    legacy.execute(
        "INSERT INTO jobs(kind,id,status,created_at,updated_at,config_id,commit_hash,payload) "
        "VALUES('docs','docs-0123456789ab','ready','2026-12-01T00:00:00+00:00','2026-12-01T00:00:00+00:00',NULL,?,?)",
        (DOCS, payload),
    )
    legacy.commit()
    legacy.close()

    store = DeploymentStore(db_path=path)
    kept = store.get("docs", "docs-0123456789ab")
    assert kept is not None and kept.status == "ready" and kept.commit == DOCS

    with sqlite3.connect(path) as db:
        jobs_sql = db.execute("SELECT sql FROM sqlite_master WHERE name='jobs'").fetchone()[0]
        workers_sql = db.execute("SELECT sql FROM sqlite_master WHERE name='workers'").fetchone()[0]
        assert "CHECK(kind IN" not in jobs_sql and "CHECK(kind IN" not in workers_sql
        assert db.execute("SELECT name FROM sqlite_master WHERE name='jobs_queue'").fetchone() is not None

    store.set_submissions(True)
    store.set_enabled(True)
    staged = store.enqueue("staging", commit=COMMIT)
    assert staged.deploy_id.startswith("stg-")
    DeploymentStore(db_path=path)  # a second start finds nothing to rebuild
    assert store.get("staging", staged.deploy_id).commit == COMMIT


# --- Executor ---------------------------------------------------------------------------------------------------


@pytest.fixture
def headless(monkeypatch):
    monkeypatch.setattr(staging_deploy, "ensure_headless_ssh_config", lambda: None)


def test_staging_job_runs_deploy_staging_at_its_pinned_commit_and_reports_ready(store, headless):
    job = store.enqueue("staging", commit=COMMIT, with_testing_worker=True)
    calls: dict[str, object] = {}

    def fake_deploy(cfg, **kwargs):
        calls.update(kwargs)
        calls["host"] = cfg.host
        kwargs["log_cb"]("Using token ghp_super_secret_token for the pull")
        return 0

    result = staging_deploy.execute_staging_deploy(
        job.deploy_id, store,
        config_fn=_valid_config,
        checkout_fn=_fake_checkout,
        ssh_check_fn=lambda _cfg: True,
        docker_check_fn=lambda _cfg: (True, "Docker OK"),
        deploy_fn=fake_deploy,
        revision_fn=lambda domain: COMMIT,
    )
    assert result.status == "ready"
    assert result.target_url == "https://staging.apps.example.com"
    assert calls["dashboard_commit"] == COMMIT
    assert calls["with_testing_worker"] is True
    assert calls["host"] == "203.0.113.10"
    assert isinstance(calls["factory_root"], Path)
    assert "ghp_super_secret_token" not in "\n".join(result.logs)
    assert store.admission_status()["owner"] is None


def test_staging_job_fails_when_the_stack_reports_another_commit(store, headless):
    job = store.enqueue("staging", commit=COMMIT)
    result = staging_deploy.execute_staging_deploy(
        job.deploy_id, store,
        config_fn=_valid_config,
        checkout_fn=_fake_checkout,
        ssh_check_fn=lambda _cfg: True,
        docker_check_fn=lambda _cfg: (True, "Docker OK"),
        deploy_fn=lambda _cfg, **_kwargs: 0,
        revision_fn=lambda domain: NEXT,
    )
    assert result.status == "failed"
    assert result.error == f"Staging Factory reports {NEXT}; expected {COMMIT}."


def test_staging_job_fails_on_a_nonzero_deploy_exit_and_names_missing_settings(store, headless):
    job = store.enqueue("staging", commit=COMMIT)
    failed = staging_deploy.execute_staging_deploy(
        job.deploy_id, store,
        config_fn=_valid_config,
        checkout_fn=_fake_checkout,
        ssh_check_fn=lambda _cfg: True,
        docker_check_fn=lambda _cfg: (True, "Docker OK"),
        deploy_fn=lambda _cfg, **_kwargs: 1,
        revision_fn=lambda domain: COMMIT,
    )
    assert failed.status == "failed"
    assert failed.error == "Staging Factory deploy failed with exit code 1."

    second = store.enqueue("staging", commit=NEXT)
    missing = staging_deploy.execute_staging_deploy(
        second.deploy_id, store,
        config_fn=lambda: {"GH_TOKEN": "", "APPS_BASE_DOMAIN": "apps.example.com"},
        checkout_fn=_fake_checkout,
    )
    assert missing.status == "failed"
    assert missing.error.startswith("Missing required deployment settings: GH_TOKEN")


# --- Verification and recovery ---------------------------------------------------------------------------------


def test_staging_revision_requires_the_staging_role(monkeypatch):
    monkeypatch.setattr(staging_deploy, "read_staging_health", lambda _domain: {"instance_role": "live"})
    try:
        staging_deploy.staging_revision("apps.example.com")
    except RuntimeError as exc:
        assert "instance_role='live'" in str(exc)
    else:
        raise AssertionError("a non-staging health must not verify")

    monkeypatch.setattr(staging_deploy, "read_staging_health",
                        lambda _domain: {"instance_role": "staging", "dashboard_commit": COMMIT})
    assert staging_deploy.staging_revision("apps.example.com") == COMMIT


def test_staging_recovery_finalizes_at_its_commit_or_fails_at_another(monkeypatch):
    record = SimpleNamespace(commit=COMMIT)
    values = {"APPS_BASE_DOMAIN": "apps.example.com"}
    monkeypatch.setattr(_recovery, "staging_revision", lambda _domain: COMMIT)
    assert _recovery._recover_staging(record, values, "finalized") == "finalized"
    with pytest.raises(RuntimeError, match="different revision"):
        _recovery._recover_staging(record, values, "failed")

    monkeypatch.setattr(_recovery, "staging_revision", lambda _domain: NEXT)
    assert _recovery._recover_staging(record, values, "failed") == "failed"
    with pytest.raises(RuntimeError, match="expected"):
        _recovery._recover_staging(record, values, "finalized")


def test_staging_recovery_refuses_a_restore_outcome(store):
    job = store.enqueue("staging", commit=COMMIT)
    store.update("staging", job.deploy_id, recovery_required=True)
    with pytest.raises(ValueError, match="finalized|failed"):
        _recovery.recover("staging", job.deploy_id, "restored", store=store)


# --- Registry, archives and reservations ----------------------------------------------------------------------


def test_every_declared_kind_has_an_archive_prefix_and_a_reservation_scope():
    assert _archive.PREFIXES == {"dashboard": "dash-", "docs": "docs-", "resources": "res-", "staging": "stg-"}
    assert {kind.name for kind in DEPLOY_KINDS} == set(DEPLOY_KIND_SCOPES)
    assert DEPLOY_KIND_SCOPES["staging"] == "staging"


# --- Submission -------------------------------------------------------------------------------------------------


class _SubmitStore:
    def __init__(self):
        self.calls: list[dict] = []

    def control_status(self):
        return {"enabled": True, "submissions": True, "active_config": "factory-config-" + "a" * 40}

    def list_jobs(self, _kind=None):
        return []

    def enqueue(self, kind, commit=None, *, with_testing_worker=False):
        self.calls.append({"kind": kind, "commit": commit, "with_testing_worker": with_testing_worker})
        return {
            "kind": kind, "deploy_id": "stg-0123456789ab", "status": "queued",
            "current_label": "Queued Staging Factory deployment", "commit": commit, "commit_short": commit[:7],
            "logs": [], "error": None, "created_at": "2026-12-14T00:00:00+00:00",
            "updated_at": "2026-12-14T00:00:00+00:00", "with_testing_worker": with_testing_worker,
            "config_id": "factory-config-private", "claimed_by": "private-worker",
        }


def test_staging_submission_pins_main_and_forwards_the_testing_worker_option(monkeypatch):
    store = _SubmitStore()
    monkeypatch.setattr(_server, "_store", lambda: store)
    monkeypatch.setattr(_server, "SnapshotStore", lambda: SimpleNamespace(get=lambda _identity: _valid_config()))
    monkeypatch.setattr(_server, "resolve_main", lambda values: COMMIT)
    monkeypatch.setattr(_server, "ReservationLedger", lambda: SimpleNamespace(check=lambda **_kw: None))
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")

    response = TestClient(_server.app).post(
        "/api/staging/deploy", auth=("operator", "secret"), json={"with_testing_worker": True},
    )
    assert response.status_code == 202
    assert store.calls == [{"kind": "staging", "commit": COMMIT, "with_testing_worker": True}]
    assert "config_id" not in response.json()
    assert "claimed_by" not in response.json()


def test_staging_submission_without_a_resolvable_main_is_refused(monkeypatch):
    monkeypatch.setattr(_server, "_store", _SubmitStore)
    monkeypatch.setattr(_server, "SnapshotStore", lambda: SimpleNamespace(get=lambda _identity: _valid_config()))

    def unreachable(_values):
        raise RuntimeError("GitHub source checkout failed")

    monkeypatch.setattr(_server, "resolve_main", unreachable)
    monkeypatch.setattr(_server, "ReservationLedger", lambda: SimpleNamespace(check=lambda **_kw: None))
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    response = TestClient(_server.app).post("/api/staging/deploy", auth=("operator", "secret"), json={})
    assert response.status_code == 503
    assert "Could not pin main" in response.json()["detail"]
