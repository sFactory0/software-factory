"""A Deploy Factory Dashboard job pinned to another revision hands off before it touches the host (ADR 0215)."""

from pathlib import Path

from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments._pipeline import execute

NEW, OLD = "a" * 40, "b" * 40
CONFIG = "factory-config-" + "c" * 40


class HandoffRuntime:
    """Records what the pipeline asks for; a host-changing call before the handoff fails the test."""

    def __init__(self):
        self.calls = []

    def checkout(self, path, commit):
        self.calls.append("checkout")
        return Path("/unused")

    def hand_off_coordinator(self, store, deploy_id, record, source):
        self.calls.append("hand_off_coordinator")
        return store.update("dashboard", deploy_id, status="queued", claimed_by=None,
                            current_label=f"Waiting for Deployment Backend {record.commit_short}")

    def __getattr__(self, name):
        raise AssertionError(f"the pipeline reached the host before the handoff: {name}")


def test_a_mismatched_revision_hands_off_before_any_maintenance_window_opens(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_REVISION", OLD)
    store = DeploymentStore(root_dir=tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    job = store.enqueue("dashboard", commit=NEW, config_id=CONFIG)
    runtime = HandoffRuntime()

    result = execute(job.deploy_id, store, runtime_factory=lambda log: runtime)

    assert runtime.calls == ["checkout", "hand_off_coordinator"]
    assert result.status == "queued"
    assert result.current_label == f"Waiting for Deployment Backend {NEW[:7]}"
