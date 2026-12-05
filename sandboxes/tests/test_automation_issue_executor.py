"""Issue-specific inputs and publication outcomes through the public executor."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from sandbox.automation_runtime import RuntimeExecutor
from sandbox.automations import AutomationStore, Task
from sandbox.automations._models import IssueSnapshot


@pytest.fixture
def execution(tmp_path):
    """Keep SQLite/checkpoints real; script only Docker, GitHub, and sign-ins."""
    store = AutomationStore(tmp_path / "factory.db")
    task = Task(id="settings", name="Issue settings", repo="org/repo", branch="main",
                prompt="Implement the selected issue", issue_labels=["legacy-batch"],
                readiness={"ready": True}, image_digest="sha256:" + "a" * 64,
                models=[{"provider": "codex", "model": "fixture", "sign_in_id": "fixture"}])
    store.create_task(task)
    issue = IssueSnapshot(repo=task.repo, number=42, title="Selected specification",
                          body="Implement only this issue", url="https://example.invalid/issues/42",
                          updated_at="2026-12-05T00:00:00Z", fingerprint="snapshot-42",
                          labels=["ready-for-agent"])
    run, _, _ = store.claim_issue_run(task, issue)
    claimed, fence = store.claim_worker_run(run.id, "fixture-worker", datetime.now(timezone.utc))
    state = SimpleNamespace(guard_issue=None, batch_calls=0, publication_calls=0,
                            decision="no_change", publication={"state": "published"})

    class Docker:
        def __init__(self, root, run_id):
            self.directory = root / "automations" / "runs" / run_id
            self.state, self.workspace, self.output = (self.directory / name for name in ("state", "workspace", "output"))
            self.name, self.message_id = "fixture-container", None
            state.container = self

        def prepare(self):
            for directory in (self.state, self.workspace, self.output):
                directory.mkdir(parents=True, exist_ok=True)

        def inspect(self):
            return None

        def start(self, _image):
            return self.name

        def tool(self, name, **_kwargs):
            return {"projects": [{"id": "fixture-project", "workspaceRoot": "/workspace"}]} if name == "t3_project_list" else {}

        def command(self, *_args, **_kwargs):
            return SimpleNamespace(returncode=0)

        def control(self, *, rpc, payload):
            if payload["type"] == "message.dispatch":
                self.message_id = payload["messageId"]
            return {}

        def projection(self, _thread):
            return {"thread": {"runtimeMode": "full-access"}, "runtimeRequests": [],
                    "runs": [{"id": "fixture-run", "userMessageId": self.message_id, "status": "completed"}],
                    "turnItems": [{"runId": "fixture-run", "type": "assistant_message", "text": json.dumps({
                        "decision": state.decision, "summary": "Fixture result", "verification_commands": [["verify"]]})}]}

        def threads(self):
            return {"threads": []}

        def stop(self):
            pass

        def stage(self, _image, argv, **_kwargs):
            if "result.bundle" in " ".join(argv):
                (self.output / "result.bundle").write_text("fixture bundle")
            return SimpleNamespace(returncode=0)

    class GitHub:
        def __init__(self, *_args):
            pass

        def open_pr_guard(self, _task, *, issue=None):
            state.guard_issue = issue
            return None

        def prepare_checkout(self, *_args):
            return "b" * 40

        def eligible_issues(self, _task):
            state.batch_calls += 1
            return [{"number": 999, "body": "Unrelated legacy batch issue"}]

        def prepare_publication(self, *_args, **_kwargs):
            state.publication_calls += 1
            return state.publication

    class Credentials:
        unavailable = []

        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def save(self):
            pass

        def selection(self, _selection):
            return {"instanceId": "codex", "model": "fixture", "options": {}}

    checker = lambda _root: SimpleNamespace(preflight=lambda *_: {"readiness": {"ready": True}})
    runtime = RuntimeExecutor(SimpleNamespace(root_dir=tmp_path), store, docker_factory=Docker,
                              github_factory=GitHub, credentials_factory=Credentials, checker_factory=checker)
    return SimpleNamespace(runtime=runtime, store=store, task=task, run=claimed, fence=fence, issue=issue, state=state)


def test_issue_execution_stages_only_selected_snapshot_and_scopes_pr_guard(execution):
    value = execution
    result = value.runtime.execute(value.task, value.run, fence=value.fence)

    assert result["status"] == "no_change", result
    staged = json.loads((value.state.container.state / "task-inputs" / "eligible-issues.json").read_text())
    assert staged == [value.issue.model_dump()]
    assert value.state.batch_calls == 0
    assert value.state.guard_issue == value.issue


def test_publication_revalidation_needs_decision_remains_operator_outcome(execution):
    value = execution
    value.state.decision = "implement"
    value.state.publication = {"state": "needs_decision", "detail": "Selected issue changed during execution"}

    result = value.runtime.execute(value.task, value.run, fence=value.fence)

    assert result["status"] == "needs_decision", result
    assert value.store.get_run(value.run.id).status == "needs_decision"
    assert value.state.publication_calls == 1
