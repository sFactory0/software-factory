"""A dashboard-only retry verifies the live Factory Backend at every level of a retry chain (ADR 0215 decision 13)."""

from __future__ import annotations

from pathlib import Path

import pytest

from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments._pipeline import execute

NEW, OLD = "a" * 40, "b" * 40  # the commit the first run pinned, and the commit the Factory Backend ran before it
NEW_CONFIG, OLD_CONFIG = "config-new", "config-old"  # snapshot identities of the pinned and the previous configuration


class ChainRuntime:
    """A Factory Backend that only a full run can replace, and a Vercel release that fails a set number of times."""

    def __init__(self, *, backend_changed: bool, vercel_failures: int):
        self.values = {"CONFIG": NEW_CONFIG}
        self.origin = "https://factory.test"
        self.backend_changed = backend_changed
        self.vercel_failures = vercel_failures
        self.live_commit, self.live_config = OLD, OLD_CONFIG
        self.checked_out: dict[str, str] = {}
        self.verified: list[str] = []  # every commit a verify read, across runs
        self.deployed: list[str] = []  # every configuration a backend swap deployed, across runs

    def checkout(self, path: Path, commit: str) -> Path:
        (path / "sandboxes" / "sandbox").mkdir(parents=True)
        (path / "sandboxes" / "sandbox" / "server.py").write_text("", encoding="utf-8")
        self.checked_out[path.name] = commit
        return path

    def previous_configuration(self):
        return {"CONFIG": self.live_config}

    def snapshot(self, values):
        return values["CONFIG"]

    def version(self):
        return {"commit": self.live_commit}

    def component_changes(self, commit, previous):
        return {"backend": self.backend_changed, "vercel_dashboard": True}

    def preflight_backend(self, root, rollback_baseline=False, pinned_commit_accepted=False):
        pass

    def stop_backend(self):
        pass

    def deploy_backend(self, source, config_secret):
        self.deployed.append(config_secret)
        self.live_commit, self.live_config = self.checked_out[source.name], config_secret

    def verify_backend(self, commit):
        self.verified.append(commit)
        if commit != self.live_commit:
            raise RuntimeError(f"Factory Backend did not report expected revision {commit}.")

    def use_verified_configuration(self, secret):
        if secret != self.live_config:
            raise RuntimeError("Backend configuration changed since this partial deployment; start a new deployment.")

    def release_vercel_dashboards(self, commit, **kwargs):
        if self.vercel_failures:
            self.vercel_failures -= 1
            raise RuntimeError("Vercel dashboard release failed")
        return {}


@pytest.fixture
def store(tmp_path):
    host_store = DeploymentStore(root_dir=tmp_path)
    host_store.set_submissions(True)
    host_store.set_enabled(True)
    host_store.activate_config("factory-config-" + "c" * 40)
    return host_store


def _submit(store):
    job = store.jobs("dashboard").create()
    return store.jobs("dashboard").update(job.deploy_id, commit=NEW, commit_short=NEW[:7])


def _run(store, deploy_id, runtime):
    return execute(deploy_id, store, runtime_factory=lambda _log: runtime, sleep=lambda _seconds: None)


@pytest.mark.parametrize("backend_changed", [True, False], ids=["backend-updated", "backend-unchanged"])
def test_retry_of_a_retry_verifies_the_live_backend_at_both_levels(store, backend_changed):
    runtime = ChainRuntime(backend_changed=backend_changed, vercel_failures=2)
    live = NEW if backend_changed else OLD
    live_config = NEW_CONFIG if backend_changed else OLD_CONFIG

    first = _run(store, _submit(store).deploy_id, runtime)
    assert first.status == "partial" and first.backend_verified

    # Level 1: the retry starts unverified, verifies the commit the backend runs, and a failed release stays partial.
    retry = store.retry_dashboard(first.deploy_id)
    assert retry.backend_verified is False
    reads = len(runtime.verified)
    once = _run(store, retry.deploy_id, runtime)
    assert once.status == "partial" and once.backend_verified
    assert runtime.verified[reads:] == [live]

    # Level 2: a retry of that retry verifies the same live backend and configuration.
    again = store.retry_dashboard(once.deploy_id)
    reads = len(runtime.verified)
    done = _run(store, again.deploy_id, runtime)
    assert done.status == "ready"
    assert runtime.verified[reads:] == [live]
    assert runtime.live_config == live_config
    assert runtime.deployed == ([NEW_CONFIG] if backend_changed else [])  # no retry replaces the backend
