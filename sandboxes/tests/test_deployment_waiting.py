"""Shared durable waiting checkpoints, explicit Refresh, guards, and maintenance ordering."""

from __future__ import annotations

from contextlib import contextmanager

from fastapi.testclient import TestClient
import pytest

from sandbox.dashboard_self_deploy import WaitingCheckpoint
from sandbox.deployment_host import _server, _worker
from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments._pipeline import execute
from sandbox.deployments._progress import ProviderWaitFailed, WaitingForProvider

COMMIT = "a" * 40
OLD = "b" * 40


def checkpoint(**fields) -> WaitingCheckpoint:
    values = {
        "wait_kind": "build", "kind": "dashboard", "stack": "core-factory", "commit": COMMIT,
        "plan": {"components": {}}, "workflow_file": "images.yml",
        "workflow_dispatched_at": "2026-12-20T00:00:00Z", "artifact_components": ["factory-backend"],
        "started_at": "2026-12-20T00:00:00Z", "updated_at": "2026-12-20T00:00:00Z",
    }
    values.update(fields)
    return WaitingCheckpoint.create(**values)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    host_store = DeploymentStore(root_dir=tmp_path / "state")
    host_store.set_submissions(True)
    host_store.set_enabled(True)
    host_store.activate_config("factory-config-" + "c" * 40)
    return host_store


def _job(store, kind="dashboard"):
    record = store.jobs(kind).create()
    return store.jobs(kind).update(record.deploy_id, commit=COMMIT, commit_short=COMMIT[:7])


def test_shared_checkpoint_validates_and_survives_store_reload(store):
    with pytest.raises(ValueError):
        WaitingCheckpoint.model_validate({**checkpoint().model_dump(), "extra_field": True})
    with pytest.raises(ValueError):
        WaitingCheckpoint.model_validate({**checkpoint().model_dump(), "wait_kind": "sleep"})
    job = _job(store)
    with pytest.raises(ValueError, match="waiting_checkpoint"):
        store.jobs("dashboard").update(job.deploy_id, status="waiting")
    saved = store.jobs("dashboard").update(
        job.deploy_id, status="waiting", waiting_checkpoint=checkpoint().model_dump(),
        current_label="Waiting for GitHub image build",
    )
    reloaded = DeploymentStore(root_dir=store.db_path.parent).get("dashboard", saved.deploy_id)
    assert reloaded.status == "waiting"
    assert reloaded.waiting_checkpoint["commit"] == COMMIT
    assert reloaded.waiting_checkpoint["workflow_dispatched_at"] == "2026-12-20T00:00:00Z"


def test_waiting_guards_only_same_kind_and_allows_supersede(store):
    waiting = _job(store)
    store.update("dashboard", waiting.deploy_id, status="waiting", waiting_checkpoint=checkpoint())
    # Unrelated kinds, including kinds sharing the VPS host slot, are not blocked.
    resources = store.enqueue("resources", commit=COMMIT)
    docs = store.enqueue("docs", commit=COMMIT)
    assert store.claim("resources", resources.deploy_id, "worker") is True
    assert store.claim("docs", docs.deploy_id, "worker") is True
    store.update("resources", resources.deploy_id, status="ready")
    store.update("docs", docs.deploy_id, status="ready")
    # Same kind stays guarded until an explicit supersede.
    with pytest.raises(RuntimeError, match="waiting for provider readiness"):
        store.enqueue("dashboard", commit=COMMIT)
    replacement = store.enqueue("dashboard", commit=COMMIT, supersede=True)
    old = store.get("dashboard", waiting.deploy_id)
    assert old.status == "failed" and "Superseded" in (old.error or "")
    assert old.waiting_checkpoint is not None
    assert replacement.deploy_id != waiting.deploy_id


SWAPPED_EVIDENCE = [
    {"backend_verified": True},
    {"component_outcomes": [{"component": "factory-backend", "action": "unchanged", "status": "passed"}]},
]


def _swapped_waiting_job(store, evidence):
    """A waiting deployment whose Factory Backend step already ran, so its backend stays running."""
    waiting = _job(store)
    store.update(
        "dashboard", waiting.deploy_id, status="waiting",
        waiting_checkpoint=checkpoint(
            wait_kind="deployment", plan={}, workflow_file=None, workflow_dispatched_at=None,
            artifact_components=[], backend_verified=True, host_verified=True,
        ),
        **evidence,
    )
    return waiting


@pytest.mark.parametrize("evidence", SWAPPED_EVIDENCE, ids=["verified-backend", "factory-backend-step"])
def test_supersede_refuses_a_waiting_job_whose_backend_step_already_ran(store, evidence):
    waiting = _swapped_waiting_job(store, evidence)

    with pytest.raises(RuntimeError, match="Refresh build status or Refresh deployment status"):
        store.enqueue("dashboard", commit=COMMIT, supersede=True)

    kept = store.get("dashboard", waiting.deploy_id)
    assert kept.status == "waiting" and kept.commit == COMMIT
    assert kept.waiting_checkpoint["commit"] == COMMIT
    assert kept.error is None


def test_supersede_route_answers_409_for_a_swapped_waiting_job(store, monkeypatch):
    waiting = _swapped_waiting_job(store, {"backend_verified": True})
    monkeypatch.setattr(_server, "_store", lambda: store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")

    response = TestClient(_server.app).post(
        "/api/dashboard/deploy", auth=("operator", "secret"), json={"commit": COMMIT, "supersede": True},
    )

    assert response.status_code == 409
    assert "Refresh deployment status" in response.json()["detail"]
    assert store.get("dashboard", waiting.deploy_id).status == "waiting"


def test_waiting_is_excluded_from_restart_recovery_and_worker_does_not_claim_it(store, monkeypatch):
    job = _job(store)
    store.update("dashboard", job.deploy_id, status="waiting", waiting_checkpoint=checkpoint())
    store.update("docs", store.enqueue("docs", commit=COMMIT).deploy_id, status="cloning",
                 claimed_by="old-worker")
    assert store.mark_interrupted(["dashboard", "docs"]) == 1
    assert store.get("dashboard", job.deploy_id).recovery_required is False
    assert store.get("docs", store.list_jobs("docs")[-1].deploy_id).recovery_required is True
    calls = []
    stopped = []
    monkeypatch.setattr(_worker, "execute_job", lambda *args: calls.append(args))
    monkeypatch.setattr(_worker.time, "sleep", lambda _s: stopped.append(True))
    _worker.run("dashboard", store=store, stop=lambda: bool(stopped))
    assert calls == []
    assert store.get("dashboard", job.deploy_id).status == "waiting"


def test_worker_releases_the_reservation_when_a_job_exits_waiting(store, monkeypatch):
    events = []

    @contextmanager
    def fake_held(*args, **kwargs):
        events.append("enter")
        try:
            yield
        finally:
            events.append("exit")

    monkeypatch.setattr(_worker, "held", fake_held)
    monkeypatch.setattr(_worker, "deploy_kind_scope", lambda _kind: "live")
    monkeypatch.setattr(_worker, "execute_job", lambda *args: events.append("execute"))
    _worker._execute_under_reservation(store, "dashboard", "dash-1")
    assert events == ["enter", "execute", "exit"]


def test_refresh_route_accepts_only_matching_scope_and_queues_continuation(store, monkeypatch):
    job = _job(store)
    store.update("dashboard", job.deploy_id, status="waiting", waiting_checkpoint=checkpoint())
    monkeypatch.setattr(_server, "_store", lambda: store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    client = TestClient(_server.app)
    auth = ("operator", "secret")
    wrong = client.post(f"/api/dashboard/deploy/{job.deploy_id}/refresh", auth=auth,
                        json={"action": "deployment"})
    assert wrong.status_code == 409
    assert "waiting for build" in wrong.json()["detail"]
    queued = client.post(f"/api/dashboard/deploy/{job.deploy_id}/refresh", auth=auth,
                         json={"action": "build"})
    assert queued.status_code == 202
    body = queued.json()
    assert body["status"] == "queued"
    assert body["waiting_checkpoint"]["refresh_requested_at"]
    assert body["waiting_checkpoint"]["wait_kind"] == "build"
    again = client.post(f"/api/dashboard/deploy/{job.deploy_id}/refresh", auth=auth,
                        json={"action": "build"})
    assert again.status_code == 409
    assert "Only a waiting" in again.json()["detail"]


def runtime_plan() -> dict:
    return {
        "version": 1, "commit": COMMIT, "components": {}, "markers": {},
        "groups": {
            "factory-backend": "b" * 64, "vercel-dashboard": "v" * 64,
            "vercel-deployer": "w" * 64,
        },
    }


class PipelineRuntime:
    def __init__(self, log, *, images_outcomes=None, vercel_outcomes=None):
        self.log = log
        self.values = {"CUSTOM_SETTING": "old", "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p",
                       "APPS_BASE_DOMAIN": "apps.example.com"}
        self.domain = "apps.example.com"
        self.origin = "https://apps.example.com"
        self.events = []
        self.live = OLD
        self.plan = runtime_plan()
        self.images_outcomes = list(images_outcomes or [])
        self.vercel_outcomes = list(vercel_outcomes or [])

    def checkout(self, path, commit):
        self.events.append(("checkout", commit))
        definition = path / "sandboxes/sandbox/server.py"
        definition.parent.mkdir(parents=True, exist_ok=True)
        definition.touch()
        return path

    def plan_artifacts(self, commit, source):
        self.events.append(("plan", commit))
        return self.plan

    def deployment_machinery_preflight(self, plan, commit):
        self.events.append(("preflight_machinery", commit))

    def require_free_space(self):
        self.events.append(("free",))

    def ensure_images(self, commit, checkout_root=None, plan=None, *, checkpoint=None):
        self.events.append(("images", checkpoint.wait_kind if checkpoint else None))
        outcome = self.images_outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def artifacts_for(self, commit):
        return []

    def outcomes_for(self, commit):
        return []

    def reclaim_host_storage(self, commit):
        self.events.append(("reclaim", commit))

    def pre_pull_images(self, commit):
        self.events.append(("prepull", commit))

    def previous_configuration(self):
        return {"CUSTOM_SETTING": "old"}

    def version(self):
        return {"commit": self.live}

    def snapshot(self, values):
        return "snap"

    def preflight_backend(self, root, rollback_baseline=False, pinned_commit_accepted=False):
        self.events.append(("preflight",))

    def close_maintenance(self, owner):
        self.events.append(("close_maintenance", owner))
        return {}

    def maintenance_status(self):
        return {"active": {}}

    def open_maintenance(self, owner):
        self.events.append(("open_maintenance", owner))

    def stop_backend(self):
        self.events.append(("stop",))

    def deploy_backend(self, source, config):
        self.events.append(("backend", config))
        self.live = COMMIT

    def verify_backend(self, commit):
        self.events.append(("verify", commit))
        assert self.live == commit

    def use_verified_configuration(self, secret):
        pass

    def verify_backend_dashboard_compatibility(self):
        self.events.append(("compatibility",))

    def verify_usage_route(self):
        self.events.append(("usage_route",))

    def verify_usage_canary(self):
        self.events.append(("usage_canary",))

    def release_vercel_dashboards(self, commit, **kwargs):
        self.events.append(("vercel", kwargs.get("checkpoint") is not None))
        outcome = self.vercel_outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def test_build_wait_exits_before_maintenance_and_refresh_verifies_then_closes(store):
    record = _job(store)
    runtime = PipelineRuntime(
        lambda _m: None,
        images_outcomes=[
            WaitingForProvider(checkpoint(plan=runtime_plan()), "image build requested"),
            WaitingForProvider(
                checkpoint(plan=runtime_plan(), refresh_requested_at="2026-12-20T00:01:00Z",
                          provider_state="in_progress", workflow_run_id=7),
                "still building",
            ),
            {"FACTORY_BACKEND_IMAGE": "img"},
        ],
    )
    waiting = execute(record.deploy_id, store, runtime_factory=lambda _log: runtime)
    assert waiting.status == "waiting"
    assert waiting.waiting_checkpoint["wait_kind"] == "build"
    assert not any(event[0] == "close_maintenance" for event in runtime.events)
    assert store.admission_status()["owner"] is None

    after_refresh = store.request_refresh("dashboard", record.deploy_id, "build")
    assert after_refresh.status == "queued"
    still = execute(record.deploy_id, store, runtime_factory=lambda _log: runtime)
    assert still.status == "waiting"
    assert still.waiting_checkpoint["provider_state"] == "in_progress"
    assert not any(event[0] == "close_maintenance" for event in runtime.events)

    store.request_refresh("dashboard", record.deploy_id, "build")
    runtime.vercel_outcomes = [{"complete": True}]
    done = execute(record.deploy_id, store, runtime_factory=lambda _log: runtime)
    assert done.status == "ready"
    assert done.waiting_checkpoint is None
    order = [event[0] for event in runtime.events]
    assert order.index("images") < order.index("close_maintenance") < order.index("stop")
    assert order.index("images") < order.index("verify") < order.index("compatibility")
    assert store.admission_status()["owner"] is None


def test_vercel_wait_keeps_verified_backend_and_failure_supports_dashboard_only_retry(store):
    record = _job(store)
    first_wait = checkpoint(
        wait_kind="deployment", kind="dashboard", stack="core-factory", plan={},
        deployment_ids={"dashboard": "dpl-1"}, deployment_states={"dashboard": "BUILDING"},
        provider_state="dashboard BUILDING", backend_verified=True, host_verified=True,
        compatibility_verified=True,
    )
    failure = ProviderWaitFailed(first_wait.touched(error="dashboard ERROR", provider_state="dashboard ERROR"),
                                 "Vercel Dashboard deployment failed for aaaaaaa: dashboard ERROR.")
    ready = {"complete": True}
    runtime = PipelineRuntime(
        lambda _m: None, images_outcomes=[{}, {}, {}],
        vercel_outcomes=[WaitingForProvider(first_wait, "Vercel submitted"), failure, ready],
    )
    waiting = execute(record.deploy_id, store, runtime_factory=lambda _log: runtime)
    assert waiting.status == "waiting" and waiting.backend_verified is True
    assert "open_maintenance" in [event[0] for event in runtime.events]
    assert waiting.waiting_checkpoint["wait_kind"] == "deployment"

    store.request_refresh("dashboard", record.deploy_id, "deployment")
    partial = execute(record.deploy_id, store, runtime_factory=lambda _log: runtime)
    assert partial.status == "partial" and partial.backend_verified is True
    assert partial.waiting_checkpoint["error"] == "dashboard ERROR"
    assert "Vercel Dashboard deployment failed" in (partial.error or "")

    retry = store.retry_dashboard(partial.deploy_id)
    done = execute(retry.deploy_id, store, runtime_factory=lambda _log: runtime)
    assert done.status == "ready"
    assert done.backend_verified is True and done.waiting_checkpoint is None
    assert ("backend", "snap") in runtime.events  # only the first run replaced the backend
    assert runtime.events.count(("backend", "snap")) == 1


def test_docs_waiting_checkpoint_and_explicit_refresh(store):
    from sandbox import docs_deploy

    record = _job(store, "docs")
    store.jobs("docs").update(record.deploy_id, status="cloning", commit=None, commit_short=None)
    published = {"id": "dpl-docs-1", "url": "https://docs-1.vercel.app", "state": "BUILDING"}
    env = {"GH_ORG_NAME": "acme", "GH_TOKEN": "tok", "FACTORY_DOCS_VERCEL_PROJECT_ID": "prj_docs",
           "APPS_BASE_DOMAIN": "apps.example.com"}
    import os
    from unittest.mock import patch

    def build(repo_dir, **kwargs):
        site = repo_dir / "site"
        site.mkdir(parents=True, exist_ok=True)
        docs_deploy.write_deploy_info_json(site, commit=kwargs["commit"], commit_short=kwargs["commit_short"])
        return site

    with patch.dict(os.environ, env, clear=True), patch(
        "sandbox.docs_deploy.read_full_head_commit", return_value=COMMIT,
    ):
        waiting = docs_deploy.execute_docs_deploy(
            record.deploy_id, store=store,
            clone_fn=lambda dest, **_kwargs: "aaaaaaa", build_fn=build,
            publish_fn=lambda *_a, **_kw: published,
        )
    assert waiting.status == "waiting"
    assert waiting.waiting_checkpoint["wait_kind"] == "deployment"
    assert waiting.waiting_checkpoint["deployment_ids"] == {"docs": "dpl-docs-1"}

    store.request_refresh("docs", record.deploy_id, "deployment")
    refreshed = docs_deploy.execute_docs_deploy(
        record.deploy_id, store=store,
        refresh_fn=lambda cp: (("ready", cp.touched(provider_state="READY", refresh_requested_at=None), None)),
    )
    assert refreshed.status == "ready"
    assert refreshed.waiting_checkpoint is None
