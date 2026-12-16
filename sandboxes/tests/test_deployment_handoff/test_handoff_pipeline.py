"""A Core Factory Stack job refuses stale deployment machinery before any host change (ADR 0215 amendment)."""

from pathlib import Path

from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments._pipeline import execute

NEW, OLD = "a" * 40, "b" * 40
CONFIG = "factory-config-" + "c" * 40


class PreflightRuntime:
    """Records pipeline calls; a host-changing call after the preflight refusal fails the test."""

    def __init__(self):
        self.calls = []

    def checkout(self, path, commit):
        self.calls.append("checkout")
        return Path("/unused")

    def plan_artifacts(self, commit, source):
        self.calls.append("plan")
        return {"groups": {"deployment-backend": "f" * 64}}

    def deployment_machinery_preflight(self, plan, commit):
        self.calls.append("preflight")
        raise RuntimeError(
            "Core Factory Stack deployment refused: the running Deployment Backend is out of date. "
            "Deploy the Core Deployment Stack first from the Factory Dashboard "
            "(Factory Settings → Deployment → Deploy Core Deployment Stack)."
        )

    def __getattr__(self, name):
        raise AssertionError(f"the pipeline reached the host before the preflight refusal: {name}")


def test_stale_deployment_machinery_is_refused_before_any_host_change(tmp_path):
    store = DeploymentStore(root_dir=tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    job = store.enqueue("dashboard", commit=NEW, config_id=CONFIG)
    runtime = PreflightRuntime()

    result = execute(job.deploy_id, store, runtime_factory=lambda log: runtime)

    assert runtime.calls == ["checkout", "plan", "preflight"]
    assert result.status == "failed"
    assert "Deploy Core Deployment Stack" in (result.error or "")
    assert store.admission_status()["owner"] is None
