"""Selective deployment artifacts, provenance resolution, and phase/outcome tracking."""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
from types import SimpleNamespace

import httpx
import pytest

from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments import _artifacts
from sandbox.deployments._artifact_resolution import ensure_deployment_artifacts
from sandbox.deployments._pipeline import execute
from sandbox.deployments._runtime_ops import target_fingerprints

pytestmark = pytest.mark.slow_sandbox


COMMIT = "a" * 40
OLD = "b" * 40
SOURCE = "c" * 40


def _touch(root: Path, name: str, text: str = "x\n") -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _mini_repo(root: Path) -> Path:
    for name in (
        "pyproject.toml", "readme.md", "sandboxes/Dockerfile", "sandboxes/sandbox/web.py",
        "dashboard/Dockerfile", "dashboard/package.json", "dashboard/apps/web/page.tsx",
        "dashboard-deployer/Dockerfile", "dashboard-deployer/package.json",
        "deployment-backend/Dockerfile", "deployment-backend/compose.yml", "deployment-backend/upgrade.sh",
    ):
        _touch(root, name)
    return root


def test_fingerprints_follow_declared_inputs_not_unrelated_commits(tmp_path):
    root = _mini_repo(tmp_path / "repo")
    backend_before = _artifacts.image_fingerprint(root, "factory-backend")
    dashboard_before = _artifacts.image_fingerprint(root, "dashboard-web")

    _touch(root, "dashboard/apps/web/page.tsx", "changed\n")

    assert _artifacts.image_fingerprint(root, "factory-backend") == backend_before
    assert _artifacts.image_fingerprint(root, "dashboard-web") != dashboard_before

    deployment_before = _artifacts.image_fingerprint(root, "deployment-backend-api")
    _touch(root, "sandboxes/sandbox/web.py", "changed\n")
    assert _artifacts.image_fingerprint(root, "deployment-backend-api") != deployment_before


def test_plan_is_generated_by_the_pinned_checkout_renderer(tmp_path):
    target = tmp_path / "target"
    _touch(target, "sandboxes/sandbox/__init__.py", "")
    _touch(target, "sandboxes/sandbox/deployments/__init__.py", "")
    _touch(target, "sandboxes/sandbox/deployments/_artifacts.py",
           "def artifact_plan(root, *, owner, repo, dockerhub_owner=None):\n"
           "    return {'owner': owner, 'repo': repo, 'marker': 'from-target'}\n")

    plan = _artifacts.plan_from_checkout(target, owner="Acme", repo="repo")

    assert plan == {"owner": "Acme", "repo": "repo", "marker": "from-target"}


def _artifact_plan() -> dict:
    return {
        "version": 1,
        "owner": "Acme",
        "repo": "software-factory",
        "commit": COMMIT,
        "components": {
            "factory-backend": {
                "name": "factory-backend", "kind": "image", "env_var": "FACTORY_BACKEND_IMAGE",
                "package": "software-factory-factory-backend", "fingerprint": "f" * 64,
                "tag": "input-" + "f" * 64,
                "reference": "ghcr.io/acme/software-factory-factory-backend:input-" + "f" * 64,
            },
            "deployment-backend-api": {
                "name": "deployment-backend-api", "kind": "image",
                "env_var": "DEPLOYMENT_BACKEND_API_IMAGE", "package": "software-factory-deployment-backend-api",
                "fingerprint": "e" * 64, "tag": "input-" + "e" * 64,
                "reference": "ghcr.io/acme/software-factory-deployment-backend-api:input-" + "e" * 64,
            },
        },
        "groups": {"factory-backend": "g" * 64},
        "markers": {"FACTORY_BACKEND_FINGERPRINT": "g" * 64},
    }


def _registry_handler(plan: dict, *, published: set[str], built: set[str], dispatches: list[dict],
                      labels: dict[str, str] | None = None):
    polls = {"n": 0}
    revisions = labels or {"software-factory-factory-backend": SOURCE}

    def package_of(path: str) -> str:
        parts = path.split("/")
        for marker in ("manifests", "blobs"):
            if marker in parts:
                parts = parts[:parts.index(marker)]
                break
        return parts[-1].rsplit(":", 1)[0]

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        if request.method == "HEAD" and path.startswith("/v2/"):
            package = package_of(path)
            tag = path.rsplit("/", 1)[-1]
            if tag in published:
                return httpx.Response(200, headers={"docker-content-digest": f"sha256:{package}"})
            return httpx.Response(404)
        if request.method == "GET" and path.startswith("/v2/") and "/manifests/" in path:
            package = package_of(path)
            if path.rsplit("/", 1)[-1] not in published:
                return httpx.Response(404)
            return httpx.Response(
                200, headers={"docker-content-digest": f"sha256:{package}"},
                json={"mediaType": "application/vnd.oci.image.manifest.v1+json",
                      "config": {"digest": f"sha256:cfg-{package}"}},
            )
        if request.method == "GET" and "/blobs/" in path:
            return httpx.Response(200, json={"config": {"Labels": {
                "org.opencontainers.image.revision": revisions.get(package_of(path), SOURCE),
            }}})
        if request.method == "POST" and path.endswith("/dispatches"):
            dispatches.append(json.loads(request.read()))
            return httpx.Response(204)
        if request.method == "GET" and path.endswith("/runs"):
            polls["n"] += 1
            if polls["n"] == 1:
                return httpx.Response(200, json={"workflow_runs": [{
                    "id": 7, "status": "in_progress", "conclusion": None,
                    "created_at": "2099-01-01T00:00:00Z", "html_url": "https://example/7",
                }]})
            for item in plan["components"].values():
                published.add(item["tag"])
            for item in plan["components"].values():
                built.add(item["name"])
            return httpx.Response(200, json={"workflow_runs": [{
                "id": 7, "status": "completed", "conclusion": "success",
                "created_at": "2099-01-01T00:00:00Z", "html_url": "https://example/7",
            }]})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    return handler


def test_all_published_artifacts_are_reused_with_digest_and_source_commit():
    plan = _artifact_plan()
    tags = {item["tag"] for item in plan["components"].values()}
    dispatches: list[dict] = []
    built: set[str] = set()
    with httpx.Client(transport=httpx.MockTransport(
        _registry_handler(plan, published=tags, built=built, dispatches=dispatches)
    )) as client:
        resolved = ensure_deployment_artifacts(
            plan, gh_token="ghp_tok", env={"GH_ORG_NAME": "Acme"}, http_client=client,
        )
    assert dispatches == []
    assert resolved["image_vars"]["FACTORY_BACKEND_IMAGE"].endswith(
        ":input-" + "f" * 64 + "@sha256:software-factory-factory-backend"
    )
    assert resolved["image_vars"]["FACTORY_BACKEND_FINGERPRINT"] == "g" * 64
    assert all(item["action"] == "reused" for item in resolved["outcomes"])
    assert {item["source_commit"] for item in resolved["artifacts"]} == {SOURCE}
    assert all(item["digest"].startswith("sha256:") for item in resolved["artifacts"])


def test_missing_artifacts_dispatch_once_and_exit_with_a_waiting_checkpoint():
    from sandbox.deployments._progress import WaitingForProvider

    plan = _artifact_plan()
    tags = {item["tag"] for item in plan["components"].values()}
    dispatches: list[dict] = []
    built: set[str] = set()
    handler = _registry_handler(plan, published=set(), built=built, dispatches=dispatches)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(WaitingForProvider) as raised:
            ensure_deployment_artifacts(
                plan, kind="dashboard", stack="factory", gh_token="ghp_tok",
                env={"GH_ORG_NAME": "Acme"}, http_client=client,
            )
    checkpoint = raised.value.checkpoint
    assert dispatches == [{"ref": "main", "inputs": {
        "commit": COMMIT, "stack": "factory", "selective": "true",
    }}]
    assert built == set()  # no automatic run polling or artifact verification while waiting
    assert checkpoint.wait_kind == "build"
    assert checkpoint.kind == "dashboard"
    assert checkpoint.commit == COMMIT
    assert checkpoint.stack == "factory"
    assert checkpoint.workflow_file == "images.yml"
    assert checkpoint.workflow_dispatched_at
    assert checkpoint.artifact_components == ["deployment-backend-api", "factory-backend"]
    assert checkpoint.plan["components"]["factory-backend"]["tag"] in {
        item["tag"] for item in plan["components"].values()
    }
    assert tags <= {item["tag"] for item in plan["components"].values()}


def test_workflow_has_selective_artifact_resolution_and_skip_gates():
    import yaml

    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load((root / ".github/workflows/images.yml").read_text(encoding="utf-8"))
    assert workflow[True]["workflow_dispatch"]["inputs"]["selective"]["default"] == "false"
    for job_name in ("dashboard", "deployer", "deployment-backend"):
        steps = workflow["jobs"][job_name]["steps"]
        assert any(step.get("name") == "Resolve artifact reference" for step in steps)
        build = [step for step in steps if step.get("uses", "").startswith("docker/build-push-action")][0]
        assert build["if"] == "steps.artifact.outputs.exists != 'true'"
        assert "org.opencontainers.image.revision" in build["with"]["labels"]
    action = (root / ".github/actions/environment-image/action.yml").read_text(encoding="utf-8")
    assert "org.opencontainers.image.revision" in action
    assert "org.sfactory.input-fingerprint" in action


class SelectiveRuntime:
    def __init__(self, log, *, fail_compatibility=False, fail_vercel=False):
        self.log = log
        self.values = {
            "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p", "APPS_BASE_DOMAIN": "apps.example.com",
            "GH_ORG_NAME": "Acme", "GH_TOKEN": "ghp_tok",
        }
        self.domain = "apps.example.com"
        self.origin = "https://apps.example.com"
        self.plan = _full_plan()
        self.image_vars = {
            "FACTORY_BACKEND_IMAGE": "ghcr.io/acme/backend@" + "sha256:1",
            "DASHBOARD_WEB_IMAGE": "ghcr.io/acme/dashboard@" + "sha256:2",
            **self.plan["markers"],
        }
        self.events: list[tuple] = []
        self.fail_compatibility = fail_compatibility
        self.fail_vercel = fail_vercel
        self._previous = {**self.values}
        self.restored: list[tuple] = []

    def checkout(self, path, commit):
        self.events.append(("checkout", commit))
        (path / "sandboxes/sandbox").mkdir(parents=True, exist_ok=True)
        (path / "sandboxes/sandbox/server.py").write_text("", encoding="utf-8")
        return path

    def plan_artifacts(self, commit, source):
        self.events.append(("plan", commit))
        return self.plan

    def deployment_machinery_preflight(self, plan, commit):
        self.events.append(("preflight_machinery", commit))

    def ensure_images(self, commit, source, plan=None):
        self.events.append(("ensure", commit))
        return self.image_vars

    def artifacts_for(self, commit):
        return [{"component": "factory-backend", "fingerprint": "f" * 64,
                 "digest": "sha256:1", "source_commit": OLD, "reference": "ghcr.io/acme/backend@sha256:1"}]

    def outcomes_for(self, commit):
        return [{"component": "factory-backend", "action": "reused", "status": "passed",
                 "fingerprint": "f" * 64, "digest": "sha256:1", "source_commit": OLD}]

    def require_free_space(self):
        self.events.append(("free",))

    def previous_configuration(self):
        self.events.append(("previous_configuration",))
        return dict(self._previous)

    def version(self):
        self.events.append(("version",))
        return {"commit": OLD}

    def snapshot(self, values):
        return "snap"

    def preflight_backend(self, root, rollback_baseline=False):
        self.events.append(("preflight",))

    def reclaim_host_storage(self, commit):
        self.events.append(("reclaim", commit))

    def pre_pull_images(self, commit):
        self.events.append(("prepull", commit))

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

    def verify_backend(self, commit):
        self.events.append(("verify", commit))

    def use_verified_configuration(self, secret):
        self.events.append(("use_verified", secret))

    def verify_backend_dashboard_compatibility(self):
        self.events.append(("compatibility",))
        if self.fail_compatibility:
            raise RuntimeError("Compatibility preflight failed")

    def verify_usage_route(self):
        self.events.append(("usage_route",))

    def verify_usage_canary(self):
        self.events.append(("usage_canary",))

    def release_vercel_dashboards(self, commit, **kwargs):
        self.events.append(("vercel", commit, tuple(kwargs.get("kinds") or ())))
        if self.fail_vercel:
            raise RuntimeError("Vercel Factory Dashboard failed")
        return {"complete": True}


def _full_plan() -> dict:
    return {
        "version": 1, "owner": "Acme", "repo": "software-factory", "commit": COMMIT,
        "components": {},
        "markers": {
            "FACTORY_BACKEND_FINGERPRINT": "b" * 64,
            "FACTORY_DASHBOARD_VERCEL_FINGERPRINT": "v" * 64,
            "DEPLOYMENT_BACKEND_FINGERPRINT": "c" * 64,
            "FACTORY_DEPLOYER_VERCEL_FINGERPRINT": "w" * 64,
        },
        "groups": {
            "factory-backend": "b" * 64,
            "deployment-backend": "c" * 64,
            "vercel-dashboard": "v" * 64,
            "vercel-deployer": "w" * 64,
        },
    }


@pytest.fixture(autouse=True)
def _coordinator_at_commit(monkeypatch):
    monkeypatch.setenv("FACTORY_REVISION", COMMIT)
    monkeypatch.delenv("FACTORY_ARTIFACT_FINGERPRINT", raising=False)


def _store(tmp_path):
    store = DeploymentStore(root_dir=tmp_path)
    store.set_submissions(True)
    store.set_enabled(True)
    return store


def _seed_applied(store, values: dict, *, old=("vercel_dashboard",)):
    plan = _full_plan()
    targets = target_fingerprints(plan, values)
    applied = {key: value for key, value in targets.items() if key not in old}
    store.write_control("release_fingerprints", json.dumps(applied, sort_keys=True))


def _job(store):
    record = store.jobs("dashboard").create()
    return store.jobs("dashboard").update(record.deploy_id, commit=COMMIT, commit_short=COMMIT[:7])


def test_dashboard_only_change_skips_backend_and_records_provenance_and_timings(tmp_path):
    store = _store(tmp_path)
    runtime = SelectiveRuntime(lambda _m: None)
    _seed_applied(store, runtime.values)
    record = _job(store)

    result = execute(record.deploy_id, store, runtime_factory=lambda _log: runtime)

    assert result.status == "ready"
    assert ("preflight_machinery", COMMIT) in runtime.events
    assert ("stop",) not in runtime.events
    assert ("backend", "snap") not in runtime.events
    assert ("vercel", COMMIT, ("dashboard",)) in runtime.events
    assert not any(event[0] in ("dashboard", "restore_dashboard") for event in runtime.events)
    assert result.artifacts[0]["source_commit"] == OLD
    assert result.artifacts[0]["digest"] == "sha256:1"
    assert not any(item["phase"] == "factory-dashboard-host" for item in result.phase_timings)
    assert any(item["phase"] == "vercel-dashboards" for item in result.phase_timings)
    outcomes = {(item["component"], item["action"]): item for item in result.component_outcomes}
    assert outcomes[("vercel-dashboard", "updated")]["fingerprint"] == target_fingerprints(
        runtime.plan, runtime.values
    )["vercel_dashboard"]
    assert not any(component in {"factory-dashboard-web", "deployment-dashboard-fallback", "vercel-deployer",
                                 "deployment-backend"}
                   for component, _ in outcomes)


def test_changed_backend_verifies_host_stack_before_reopening_admission(tmp_path):
    store = _store(tmp_path)
    runtime = SelectiveRuntime(lambda _m: None)
    core_targets = {key: value for key, value in target_fingerprints(runtime.plan, runtime.values).items()
                    if key in {"backend", "vercel_dashboard"}}
    store.write_control("release_fingerprints", json.dumps({}, sort_keys=True))
    record = _job(store)

    result = execute(record.deploy_id, store, runtime_factory=lambda _log: runtime)

    assert result.status == "ready"
    assert runtime.events.index(("prepull", COMMIT)) < runtime.events.index(
        ("close_maintenance", record.deploy_id)
    ) < runtime.events.index(("stop",))
    assert ("backend", "snap") in runtime.events
    order = [event[0] for event in runtime.events]
    assert order.index("stop") < order.index("compatibility") \
        < order.index("usage_route") < order.index("open_maintenance") < order.index("usage_canary") \
        < order.index("vercel")
    assert ("vercel", COMMIT, ("dashboard",)) in runtime.events
    assert any(item["phase"] == "factory-backend-replace" for item in result.phase_timings)
    outcomes = {(item["component"], item["action"]) for item in result.component_outcomes}
    assert ("factory-backend", "updated") in outcomes
    applied = json.loads(store.read_control("release_fingerprints"))
    assert applied == core_targets


def test_failure_after_backend_replace_restores_only_the_previous_backend_before_admission(tmp_path):
    store = _store(tmp_path)
    failing = SelectiveRuntime(lambda _m: None, fail_compatibility=True)
    store.write_control("release_fingerprints", json.dumps({}, sort_keys=True))
    record = _job(store)

    result = execute(record.deploy_id, store, runtime_factory=lambda _log: failing)

    assert result.status == "failed"
    assert failing.events.index(("verify", COMMIT)) < failing.events.index(("compatibility",))
    assert failing.restored == []
    assert not any(event[0] in ("dashboard", "restore_dashboard") for event in failing.events)
    assert ("open_maintenance", record.deploy_id) in failing.events
    assert not any(event[0] == "vercel" for event in failing.events)
    # The rollback replaced the backend again with the previous configuration snapshot.
    assert sum(1 for event in failing.events if event == ("backend", "snap")) == 2


def test_vercel_failure_keeps_verified_host_stack_and_supports_retry(tmp_path):
    store = _store(tmp_path)
    failing = SelectiveRuntime(lambda _m: None, fail_vercel=True)
    store.write_control("release_fingerprints", json.dumps({}, sort_keys=True))
    record = _job(store)
    partial = execute(record.deploy_id, store, runtime_factory=lambda _log: failing)

    assert partial.status == "partial"
    assert any(item["phase"] == "usage-canary" for item in partial.phase_timings)
    assert ("open_maintenance", record.deploy_id) in failing.events
    assert not any(event[0] in ("restore_dashboard", "restore_backend") for event in failing.events)

    retry = store.retry_dashboard(partial.deploy_id)
    retrying = SelectiveRuntime(lambda _m: None)
    result = execute(retry.deploy_id, store, runtime_factory=lambda _log: retrying)

    assert result.status == "ready"
    assert ("vercel", COMMIT, ("dashboard",)) in retrying.events
    assert not any(event[0] in ("stop", "backend", "dashboard") for event in retrying.events)
