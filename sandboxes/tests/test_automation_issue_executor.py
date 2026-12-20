"""Issue-specific inputs and publication outcomes through the public executor."""

import json
import subprocess
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from sandbox.automation_runtime import RuntimeExecutor
from sandbox.automations import AutomationStore, Task
from sandbox.automations._models import IssueSnapshot


def _git(cwd, *args):
    return subprocess.run(
        ["git", "-C", str(cwd), *map(str, args)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def execution(tmp_path):
    """Keep SQLite/checkpoints real; script only Docker, GitHub, and sign-ins."""
    store = AutomationStore(tmp_path / "factory.db")
    task = Task(
        id="settings",
        name="Issue settings",
        repo="org/repo",
        branch="main",
        prompt="Implement the selected issue",
        issue_labels=["legacy-batch"],
        readiness={"ready": True},
        image_digest="sha256:" + "a" * 64,
        models=[{"provider": "codex", "model": "fixture", "sign_in_id": "fixture"}],
    )
    store.create_task(task)
    issue = IssueSnapshot(
        repo=task.repo,
        number=42,
        title="Selected specification",
        body="Implement only this issue",
        url="https://example.invalid/issues/42",
        updated_at="2026-12-05T00:00:00Z",
        fingerprint="snapshot-42",
        labels=["ready-for-agent"],
    )
    run, _, _ = store.claim_issue_run(task, issue)
    claimed, fence = store.claim_worker_run(
        run.id, "fixture-worker", datetime.now(timezone.utc)
    )
    state = SimpleNamespace(
        guard_issue=None,
        batch_calls=0,
        publication_calls=0,
        decision="no_change",
        publication={"state": "published"},
        stages=[],
        bootstrap_failure=False,
        accessible_before_bootstrap=False,
    )

    class Docker:
        def __init__(self, root, run_id):
            self.directory = root / "automations" / "runs" / run_id
            self.state, self.workspace, self.output = (
                self.directory / name for name in ("state", "workspace", "output")
            )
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
            return (
                {"projects": [{"id": "fixture-project", "workspaceRoot": "/workspace"}]}
                if name == "t3_project_list"
                else {}
            )

        def command(self, *_args, **_kwargs):
            return SimpleNamespace(returncode=0)

        def control(self, *, rpc, payload):
            if payload["type"] == "message.dispatch":
                self.message_id = payload["messageId"]
            return {}

        def projection(self, _thread):
            return {
                "thread": {"runtimeMode": "full-access"},
                "runtimeRequests": [],
                "runs": [
                    {
                        "id": "fixture-run",
                        "userMessageId": self.message_id,
                        "status": "completed",
                    }
                ],
                "turnItems": [
                    {
                        "runId": "fixture-run",
                        "type": "assistant_message",
                        "text": json.dumps(
                            {
                                "decision": state.decision,
                                "summary": "Fixture result",
                                "verification_commands": [["verify"]],
                            }
                        ),
                    }
                ],
            }

        def threads(self):
            return {"threads": []}

        def stop(self):
            pass

        def make_accessible(self):
            self.accessible = True

        def stage(self, _image, argv, **_kwargs):
            if list(argv)[:1] == ["repo-bootstrap"]:
                state.accessible_before_bootstrap = getattr(self, "accessible", False)
            self.last_stages = getattr(self, "last_stages", [])
            self.last_stages.append(list(argv))
            state.stages.append(list(argv))
            if list(argv)[:1] == ["repo-bootstrap"] and state.bootstrap_failure:
                return SimpleNamespace(returncode=1)
            if len(argv) >= 3 and argv[0] == "/bin/sh" and argv[1] == "-c" and "result.bundle" in argv[2]:
                script = argv[2].replace("/workspace", str(self.workspace)).replace("/output", str(self.output))
                return subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True)
            return SimpleNamespace(returncode=0)

    class GitHub:
        def __init__(self, *_args):
            pass

        def open_pr_guard(self, _task, *, issue=None):
            state.guard_issue = issue
            return None

        def prepare_checkout(self, _task, destination, _branch):
            destination.mkdir(parents=True, exist_ok=True)
            _git(destination, "init", "-q")
            (destination / "README.md").write_text("baseline\n")
            _git(destination, "add", "README.md")
            _git(destination, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "-qm", "Baseline")
            base_commit = _git(destination, "rev-parse", "HEAD")
            (destination / "change.txt").write_text("agent change\n")
            _git(destination, "add", "change.txt")
            _git(destination, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "-qm", "Agent change")
            return base_commit

        def eligible_issues(self, _task):
            state.batch_calls += 1
            return [{"number": 999, "body": "Unrelated legacy batch issue"}]

        def prepare_publication(self, *_args, **_kwargs):
            state.publication_calls += 1
            return state.publication

        def publish_completion_comment(self, *_args, **_kwargs):
            return {
                "state": "commented",
                "comment_url": "https://example.invalid/issues/43#comment",
            }

    class Credentials:
        unavailable = []

        def __init__(self, *_args, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        quiesced = False

        def save(self):
            pass

        def settle(self):
            self.quiesced = True

        def hold_all(self, reason):
            self.quiesced = True

        def selection(self, _selection):
            return {"instanceId": "codex", "model": "fixture", "options": {}}

    checker = lambda _root: SimpleNamespace(
        preflight=lambda *_: {"readiness": {"ready": True}}
    )
    runtime = RuntimeExecutor(
        SimpleNamespace(root_dir=tmp_path),
        store,
        docker_factory=Docker,
        github_factory=GitHub,
        credentials_factory=Credentials,
        checker_factory=checker,
    )
    return SimpleNamespace(
        runtime=runtime,
        store=store,
        task=task,
        run=claimed,
        fence=fence,
        issue=issue,
        state=state,
    )


def test_issue_execution_stages_only_selected_snapshot_and_scopes_pr_guard(execution):
    value = execution
    result = value.runtime.execute(value.task, value.run, fence=value.fence)

    assert result["status"] == "no_change", result
    staged = json.loads(
        (
            value.state.container.state / "task-inputs" / "eligible-issues.json"
        ).read_text()
    )
    assert staged == [value.issue.model_dump()]
    assert value.state.batch_calls == 0
    assert value.state.guard_issue == value.issue


def test_publication_revalidation_needs_decision_remains_operator_outcome(execution):
    value = execution
    value.state.decision = "implement"
    value.state.publication = {
        "state": "needs_decision",
        "detail": "Selected issue changed during execution",
    }

    result = value.runtime.execute(value.task, value.run, fence=value.fence)

    assert result["status"] == "needs_decision", result
    assert value.store.get_run(value.run.id).status == "needs_decision"
    assert value.state.publication_calls == 1


def _authorized_run(execution, *, bootstrap_failure: bool = False):
    value = execution
    task = Task(
        id="issue-page-settings",
        name="Issue page settings",
        repo="org/repo",
        branch="main",
        prompt="Implement the reviewed issue",
        required_checks=[["true"]],
        readiness={"ready": True},
        image_digest="sha256:" + "c" * 64,
        models=[{"provider": "codex", "model": "fixture", "sign_in_id": "fixture"}],
    )
    value.store.create_task(task)
    issue = IssueSnapshot(
        repo=task.repo,
        number=43,
        title="Reviewed issue",
        body="Implement the reviewed issue",
        url="https://example.invalid/issues/43",
        updated_at="2026-12-05T00:00:00Z",
        fingerprint="snapshot-43",
        labels=[],
    )
    run, existing, proposal = value.store.claim_issue_run(
        task,
        issue,
        source_session_id="session-43",
        issue_authorized=True,
    )
    assert existing is None and proposal is None
    value.store.release_host_lease(value.run.id, value.fence)
    claimed, fence = value.store.claim_worker_run(
        run.id, "fixture-worker", datetime.now(timezone.utc)
    )
    value.state.decision = "implement"
    value.state.bootstrap_failure = bootstrap_failure
    return task, claimed, fence


def test_issue_page_run_bootstraps_dependencies_before_dispatch(execution):
    value = execution
    task, run, fence = _authorized_run(value)

    result = value.runtime.execute(task, run, fence=fence)

    assert result["status"] == "completed", result
    assert value.state.accessible_before_bootstrap is True
    assert value.state.stages[0][:1] == ["repo-bootstrap"], value.state.stages
    assert "--include" in value.state.stages[0] and "python" in value.state.stages[0]
    assert ["true"] in value.state.stages
    assert value.state.publication_calls == 1


def test_issue_page_bootstrap_failure_stops_before_dispatch(execution):
    value = execution
    task, run, fence = _authorized_run(value, bootstrap_failure=True)

    result = value.runtime.execute(task, run, fence=fence)

    assert result["status"] == "failed", result
    assert result["failed_stage"] == "preparation"
    assert value.state.publication_calls == 0
    assert ["true"] not in value.state.stages
