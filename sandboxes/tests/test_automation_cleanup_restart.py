"""Restart checkout reconstruction plus scoped cleanup and operator-work safety."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from types import SimpleNamespace

from automation_recovery_support import git, task as make_task
from sandbox.automation_runtime._execute import RuntimeExecutor
from sandbox.automations import AutomationStore
from sandbox.automations._bundle import BundleArtifact
from sandbox.automations._checkout import rebuild_checkout


def test_rebuild_checkout_uses_committed_bundle_and_preserves_branch(tmp_path):
    seed = tmp_path / "seed"
    seed.mkdir()
    git(seed, "init", "-q")
    (seed / "README.md").write_text("base\n")
    git(seed, "add", "README.md")
    git(seed, "commit", "-qm", "Base")
    base = git(seed, "rev-parse", "HEAD")
    (seed / "change.txt").write_text("committed change\n")
    git(seed, "add", "change.txt")
    git(seed, "commit", "-qm", "Agent change")
    head = git(seed, "rev-parse", "HEAD")
    remote_dir = tmp_path / "remote.git"
    subprocess.run(
        ["git", "clone", "--bare", "-q", str(seed), str(remote_dir)], check=True
    )
    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    git(seed, "bundle", "create", str(bundle_dir / "result.bundle"), f"{base}..HEAD")
    content = (bundle_dir / "result.bundle").read_bytes()
    artifact = BundleArtifact(
        bundle_dir / "result.bundle", "1" * 32, base, head, len(content),
        hashlib.sha256(content).hexdigest(),
    )

    class Git:
        def _repo(self, task):
            return "acme/widgets", "main"

        def _token(self):
            return "synthetic"

        def _git_run(self, args, *, token, cwd=None):
            mapped = [
                str(remote_dir) if arg == "https://github.com/acme/widgets.git" else arg
                for arg in args
            ]
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(tmp_path),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
            }
            result = subprocess.run(mapped, capture_output=True, text=True, env=env)
            if result.returncode:
                raise RuntimeError("Trusted Git operation failed")
            return (result.stdout or "").strip()

    task = make_task()
    destination = tmp_path / "workspace"
    rebuilt_head, source = rebuild_checkout(
        Git(), task, destination, base_commit=base, branch="factory/automation-1",
        artifact=artifact,
    )
    assert rebuilt_head == head and source == "bundle"
    assert (destination / "change.txt").read_text() == "committed change\n"
    assert (destination / "README.md").read_text() == "base\n"
    assert git(destination, "rev-parse", "--abbrev-ref", "HEAD") == "factory/automation-1"

    base_destination = tmp_path / "base-workspace"
    rebuilt_base, base_source = rebuild_checkout(
        Git(), task, base_destination, base_commit=base, branch="factory/automation-1",
    )
    assert rebuilt_base == base and base_source == "base"
    assert not (base_destination / "change.txt").exists()
    assert git(base_destination, "rev-parse", "HEAD") == base


def _cleanup_fixture(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    operator = root / "operator-work.txt"
    operator.write_text("operator\n")
    store = AutomationStore(root / "factory.db")
    task = store.create_task(make_task())
    github = SimpleNamespace(
        open_pr_guard=lambda *args, **kwargs: None,
        prepare_publication=lambda *args, **kwargs: {"state": "no_change"},
    )

    class Docker:
        def __init__(self, _root, _run_id):
            self.state = root / "fake-state"
            self.workspace = root / "fake-workspace"
            self.output = root / "fake-output"
            self.name = "fake-container"
            self.stopped = 0

        def prepare(self):
            for path in (self.state, self.workspace, self.output):
                path.mkdir(parents=True, exist_ok=True)

        def inspect(self):
            return None

        def stop(self):
            self.stopped += 1

        def remove(self):
            pass

        def stage(self, *args, **kwargs):
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        def make_accessible(self):
            pass

        def start(self, _image):
            return "container-1"

    class Credentials:
        unavailable = []
        exhausted_quotas = set()

        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def selection(self, model):
            return {"instanceId": model.sign_in_id, "model": model.model, "options": {}}

        def save(self):
            pass

        def settle(self):
            pass

        def hold_all(self, _reason):
            pass

        @property
        def quiesced(self):
            return False

    executor = RuntimeExecutor(
        SimpleNamespace(root_dir=root),
        store,
        docker_factory=Docker,
        github_factory=lambda *_a: github,
        credentials_factory=Credentials,
        checker_factory=lambda _root: SimpleNamespace(
            preflight=lambda *_: {"readiness": {"ready": True}}
        ),
    )
    return root, operator, store, task, executor


def _preserved_directory(root, run_id):
    run_dir = root / "automations" / "runs" / run_id
    (run_dir / "workspace").mkdir(parents=True, exist_ok=True)
    (run_dir / "workspace" / "kept.txt").write_text("kept\n")
    (run_dir / "state" / "t3").mkdir(parents=True, exist_ok=True)
    (run_dir / "state" / "t3" / "thread.json").write_text("{}")
    (run_dir / "artifacts").mkdir(exist_ok=True)
    (run_dir / "artifacts" / "result.bundle").write_bytes(b"bundle")
    (run_dir / "artifacts" / "bundle.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "run_id": run_id,
                "publication_id": run_id,
                "base_commit": "a" * 40,
                "head_commit": "b" * 40,
                "bundle": "result.bundle",
            }
        )
    )
    return run_dir


def _claim_worker(store, run_id):
    from datetime import datetime, timezone

    return store.claim_worker_run(run_id, "worker", datetime.now(timezone.utc))


def test_cancellation_cleanup_keeps_host_artifacts_and_operator_work(tmp_path):
    root, operator, store, task, executor = _cleanup_fixture(tmp_path)
    run = store.create_run(task, "manual")
    claimed, fence = _claim_worker(store, run.id)
    store.update_run(run.id, fence=fence, status="cancel_requested")
    run_dir = _preserved_directory(root, run.id)

    updates = executor.execute(task, claimed, fence=fence)

    assert updates["status"] == "cancelled"
    assert operator.read_text() == "operator\n"
    assert (run_dir / "workspace" / "kept.txt").exists()
    assert (run_dir / "state" / "t3" / "thread.json").exists()
    assert (run_dir / "artifacts" / "result.bundle").exists()
    saved = store.get_run(run.id)
    assert saved.status == "cancelled"
    assert saved.checkout_survived is True
    assert saved.conversation_survived is True


def test_normal_completion_keeps_host_artifacts_and_survival_metadata(tmp_path):
    root, operator, store, task, executor = _cleanup_fixture(tmp_path)
    run = store.create_run(task, "manual")
    claimed, fence = _claim_worker(store, run.id)
    store.update_run(run.id, fence=fence, status="running")
    run_dir = _preserved_directory(root, run.id)

    executor._finish(claimed, fence, "completed", summary="Done")

    assert operator.read_text() == "operator\n"
    assert (run_dir / "workspace" / "kept.txt").exists()
    assert (run_dir / "state" / "t3" / "thread.json").exists()
    assert (run_dir / "artifacts" / "result.bundle").exists()
    saved = store.get_run(run.id)
    assert saved.status == "completed"
    assert saved.checkout_survived is True
    assert saved.conversation_survived is True
