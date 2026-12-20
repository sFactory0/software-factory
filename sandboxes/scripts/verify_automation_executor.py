"""Run the Factory executor against offline T3 drivers and a local Git publication sink."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sandbox.automation_runtime import RuntimeExecutor
from sandbox.automation_runtime._docker import RunContainer
from sandbox.automations import AutomationStore
from sandbox.automations._models import Task


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class OfflineContainer(RunContainer):
    def command(self, *args, **kwargs):
        if args and args[0] == "run":
            args = ("run", "--network", "none", *args[1:])
        return super().command(*args, **kwargs)


class FixtureCredentials:
    unavailable = []

    def __init__(self, store, task, run_id, state, ttl):
        self.state = state

    def __enter__(self):
        directory = self.state / "t3" / "userdata"
        directory.mkdir(parents=True, exist_ok=True)
        disabled = {name: {"driver": name, "enabled": False} for name in
                    ("antigravity", "opencode", "cursor", "grok", "fx", "kiro", "muse", "pi")}
        settings = {"providerInstances": {**disabled,
            "codex": {"driver": "codex", "enabled": True, "config": {
                "setupMode": "existing", "homePath": "/state/primary",
                "binaryPath": "/opt/factory-verification/codex.mjs"}},
            "claudeAgent": {"driver": "claudeAgent", "enabled": True, "config": {
                "homePath": "/state/claude", "binaryPath": "/opt/factory-verification/claude.mjs"}}},
            "autoResumeLimitedThreads": False, "snoozeLimitedThreads": False,
            "continueThreadsAfterServerUpdate": False}
        (directory / "settings.json").write_text(json.dumps(settings))
        return self

    def selection(self, entry):
        driver = {"codex": "codex", "claude": "claudeAgent", "antigravity": "antigravity"}[entry.provider]
        return {"instanceId": driver, "model": entry.model}

    def save(self):
        pass

    def __exit__(self, *args):
        pass


class LocalPublication:
    published = False

    def __init__(self, *args):
        pass

    def open_pr_guard(self, task):
        return None

    def eligible_issues(self, task):
        return []

    def prepare_checkout(self, task, destination, branch):
        git("init", "-b", "main", str(destination))
        git("-c", "user.name=Offline", "-c", "user.email=offline@example.invalid",
            "commit", "--allow-empty", "-m", "Baseline", cwd=destination)
        return git("rev-parse", "HEAD", cwd=destination)

    def prepare_publication(self, run, artifact, base, summary, verification, *, guard):
        guard()
        bundle = getattr(artifact, "path", artifact)
        assert getattr(artifact, "base_commit", base) == base
        with TemporaryDirectory() as temp:
            git("init", temp)
            git("fetch", str(bundle), "HEAD", cwd=temp)
            git("merge-base", "--is-ancestor", base, "FETCH_HEAD", cwd=temp)
            content = git("show", "FETCH_HEAD:automation-proof.txt", cwd=temp)
            assert content == "edit-before-quota\nclaude-continued-after-quota"
        assert '"exit_code":0' in verification
        LocalPublication.published = True
        return {"state": "published", "pr_url": "https://example.invalid/offline-publication-sink"}


class FixtureChecker:
    def __init__(self, *args):
        pass

    def preflight(self, task, image):
        return {"readiness": {"ready": True}}


def verify(image):
    image_id = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", image],
                              capture_output=True, text=True, check=True).stdout.strip()
    with TemporaryDirectory(prefix="factory-executor-verification-") as temp:
        root = Path(temp)
        os.environ["FACTORY_AUTOMATION_HOST_STATE_DIR"] = str(root)
        store = AutomationStore(root / "factory.db")
        task = Task(id="offline-executor", name="Offline executor", repo="example/offline", prompt="Preserve edits through a quota handoff.",
                    image_digest=image_id, readiness={"ready": True}, deadline_minutes=5,
                    models=[{"provider": "codex", "sign_in_id": "offline-primary", "model": "factory-probe"},
                            {"provider": "claude", "sign_in_id": "offline-fallback", "model": "claude-haiku-5-5"}])
        store.create_task(task)
        run = store.create_run(task, "manual")
        run, fence = store.claim_worker_run(run.id, "offline-verifier", datetime.now(timezone.utc), 600)
        driver = OfflineContainer(root, run.id)
        try:
            executor = RuntimeExecutor(SimpleNamespace(root_dir=root, db_path=store.db_path), store,
                docker_factory=OfflineContainer, credentials_factory=FixtureCredentials,
                github_factory=LocalPublication, checker_factory=FixtureChecker)
            result = executor.execute(task, run, fence=fence)
            saved = store.get_run(run.id)
            assert result["status"] == "completed", result
            assert LocalPublication.published
            assert len(saved.attempts) == 2 and saved.attempts[0]["quota_exhausted"]
            assert saved.attempts[1]["status"] == "completed"
            assert not driver.inspect()["State"]["Running"]
            assert (driver.directory / "executor.json").is_file()
            assert not (driver.state / "executor.json").exists()
            return {"executor_verified": True, "typed_quota_handoff": True,
                    "independent_verification": True, "local_bundle_publication_sink": True,
                    "controller_checkpoint_outside_agent_mounts": True, "network": "none",
                    "real_provider_requests": 0, "github_publication_verified": False}
        finally:
            driver.remove()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="factory-automation-verification:local")
    args = parser.parse_args()
    print(json.dumps(verify(args.image), indent=2))
