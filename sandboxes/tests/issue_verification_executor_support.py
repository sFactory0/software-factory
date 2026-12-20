"""Verification continuation: same thread, paused budget, and honest restart recovery."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from types import SimpleNamespace

from sandbox.automations import AutomationStore, ModelSelection
from sandbox.issue_workspace import (
    IssueVersion,
    VerificationBaseline,
    VerificationSession,
)
from sandbox.issue_workspace._executor import VerificationExecutor
from sandbox.issue_workspace._store import IssueWorkspaceStore

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)
IMAGE = "sha256:" + "a" * 64
ROUND_ONE = {
    "recommendation": "valid",
    "summary": "The Issue still applies to the current code",
    "evidence": [{"file": "src/app.py", "lines": "10-20"}],
    "questions": [
        {
            "text": "Should the old endpoint be removed?",
            "recommended_answer": "Yes, remove it in the update",
        }
    ],
}
READY = {
    "recommendation": "valid",
    "summary": "The answers confirm the Issue still applies",
    "evidence": [{"file": "src/app.py", "lines": "10-20"}],
}


def make_session(state="queued"):
    return VerificationSession(
        id="a" * 32,
        repo="acme/widgets",
        number=9,
        state=state,
        issue_version=IssueVersion(
            title="Verify this Issue",
            body="Full body",
            labels=["bug"],
            fingerprint="fingerprint",
            updated_at="2026-12-07T00:00:00Z",
        ),
        model=ModelSelection(
            provider="codex", sign_in_id="sign-in", model="verification"
        ),
    )


class FakeDocker:
    def __init__(self, root, session_id):
        self.directory = root / "automations" / "runs" / session_id
        self.state = self.directory / "state"
        self.workspace = self.directory / "workspace"
        self.output = self.directory / "output"
        self.name = "factory-automation-" + session_id
        self.message_id = None
        self.run_id = None
        self.stage_calls = []
        self.stage_returncode = 0
        self.git_head = None
        self.started = False
        self.running = False
        self.stopped = False
        self.removed = False
        self.start_calls = 0
        self.resume_calls = 0
        self.control_calls = []
        self.projection_status = "completed"
        self.failure_class = None
        self.assistant = json.dumps(READY)
        self.threads = []

    def prepare(self):
        for directory in (self.state, self.workspace, self.output):
            directory.mkdir(parents=True, exist_ok=True)

    def stage(self, image, argv, **_kwargs):
        self.stage_calls.append(argv)
        if argv[:2] == ["git", "-C"] and self.git_head is not None:
            return subprocess.CompletedProcess(argv, 0, self.git_head + "\n", "")
        return subprocess.CompletedProcess(argv, self.stage_returncode, "", "failed")

    def make_accessible(self):
        pass

    def start(self, image):
        self.started = True
        self.running = True
        self.start_calls += 1
        return self.name

    def ensure_started(self, image):
        if not self.started:
            return self.start(image)
        self.resume_calls += 1
        self.running = True
        return self.name

    def tool(self, name, **_kwargs):
        if name == "t3_project_list":
            return {"projects": [{"id": "project", "workspaceRoot": "/workspace"}]}
        return {}

    def control(self, *, rpc, payload):
        self.control_calls.append({"rpc": rpc, "payload": payload})
        if payload["type"] == "message.dispatch":
            self.message_id = payload["messageId"]
            self.prompt = payload["text"]
        if payload["type"] == "thread.create":
            self.threads.append(payload["threadId"])
        return {}

    def projection(self, thread_id):
        run = {
            "id": self.run_id or "t3-run",
            "userMessageId": self.message_id,
            "status": self.projection_status,
        }
        items = []
        if self.projection_status == "completed":
            items = [
                {
                    "runId": run["id"],
                    "type": "assistant_message",
                    "text": self.assistant,
                }
            ]
        elif self.failure_class:
            items = [
                {
                    "runId": run["id"],
                    "type": "error",
                    "ordinal": 1,
                    "failure": {"class": self.failure_class, "code": None},
                }
            ]
        return {
            "thread": {"runtimeMode": "full-access"},
            "runs": [run],
            "turnItems": items,
            "runtimeRequests": [],
        }

    def stop(self):
        self.stopped = True
        self.running = False

    def remove(self):
        self.removed = True
        self.started = False
        self.running = False


class FakeBaseline:
    def __init__(self, *, restorable=True):
        self.calls = 0
        self.restore_calls = []
        self.restorable = restorable

    def prepare(self, repo, destination):
        self.calls += 1
        (destination / "src").mkdir(parents=True, exist_ok=True)
        (destination / "src" / "app.py").write_text("def app(): pass\n")
        return VerificationBaseline(commit="b" * 40, verified_at="2026-12-07T01:00:00Z")

    def can_restore(self, repo, commit):
        return self.restorable

    def restore(self, repo, destination, commit):
        self.restore_calls.append((repo, str(destination), commit))
        (destination / "src").mkdir(parents=True, exist_ok=True)
        (destination / "src" / "app.py").write_text("def app(): pass\n")
        return VerificationBaseline(commit=commit, verified_at="2026-12-07T02:00:00Z")


class FakeCredentials:
    unavailable = []
    exhausted_quotas = set()

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        pass

    def selection(self, entry):
        return {"instanceId": "fixture", "model": entry.model, "options": {}}

    def quota_key(self, entry):
        return entry.provider, entry.sign_in_id

    def save(self):
        pass


class FakeChecker:
    def check(self, task):
        return {
            "readiness": {"ready": True, "detail": "all tools present", "checks": []},
            "image_digest": IMAGE,
        }

    def preflight(self, task, image):
        return {
            "readiness": {"ready": True, "detail": "all tools present", "checks": []}
        }


class Harness:
    def __init__(self, tmp_path):
        self.factory = SimpleNamespace(
            root_dir=tmp_path, db_path=tmp_path / "factory.db"
        )
        self.automations = AutomationStore(self.factory.db_path)
        self.clock_at = NOW
        self.store = IssueWorkspaceStore(
            self.factory.db_path,
            automations=self.automations,
            clock=lambda: self.clock_at.timestamp(),
        )
        self.baseline = FakeBaseline()
        self.docker = None

        def docker_factory(root, session_id):
            if self.docker is None:
                self.docker = FakeDocker(root, session_id)
            return self.docker

        self.executor = VerificationExecutor(
            self.factory,
            self.store,
            docker_factory=docker_factory,
            credentials_factory=FakeCredentials,
            checker_factory=lambda _root: FakeChecker(),
            baseline_factory=lambda _root: self.baseline,
            clock=lambda: self.clock_at.timestamp(),
            sleep=lambda _seconds: None,
        )
        self.store.create_or_active(make_session())
        self.claimed, self.fence = self.store.claim_queued("worker", self.clock_at)
        self.session = self.claimed
        self.docker = FakeDocker(tmp_path, self.session.id)

    def run(self, assistant=None):
        if assistant is not None:
            self.docker.assistant = json.dumps(assistant)
        return self.executor.execute(self.session, fence=self.fence)

    def claim_next(self, *, at=None, owner="worker"):
        self.clock_at = at or self.clock_at
        claimed = self.store.claim_queued(owner, self.clock_at, ttl_seconds=3600)
        assert claimed is not None
        self.claimed, self.fence = claimed
        self.session = self.claimed
        return self.claimed

    def dispatch_calls(self):
        return [
            row
            for row in self.docker.control_calls
            if row["payload"]["type"] == "message.dispatch"
        ]

    def thread_creates(self):
        return [
            row
            for row in self.docker.control_calls
            if row["payload"]["type"] == "thread.create"
        ]
