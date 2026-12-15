"""Fakes for the durable automation executor tests: a run store, a container, GitHub, and credentials."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from sandbox.automation_runtime import RuntimeExecutor
from sandbox.automations._models import ModelSelection
from sandbox.automations._models import Run
from sandbox.automations._models import Task

BASE = "a" * 40


class Store:
    def __init__(self, status="running"):
        self.row = SimpleNamespace(status=status)
        self.writes = []

    def get_run(self, _):
        return self.row

    def update_run(self, run_id, *, fence=None, **values):
        assert fence == 7
        self.writes.append(values)
        for key, value in values.items():
            setattr(self.row, key, value)
        return self.row


class Container:
    def __init__(self, projections, shells=None):
        self.projections = list(projections)
        self.shells = list(shells or [])
        self.state = Path("/tmp/automation-test-state")
        self.workspace = Path("/tmp/automation-test-workspace")
        self.name = "factory-automation-test"
        self.calls = []
        self.meta = {}
        self.stopped = False

    def prepare(self):
        pass

    def inspect(self):
        return None

    def projection(self, _):
        return self.projections.pop(0)

    def threads(self):
        return self.shells.pop(0) if self.shells else {"threads": []}

    def tool(self, tool, **kwargs):
        self.calls.append((tool, kwargs))
        if tool == "t3_thread_launch":
            return {"threadId": "thread-1", "runId": "t3-1"}
        if tool == "t3_thread_send":
            return {"runId": "t3-2"}
        return {}

    def stop(self):
        self.stopped = True

    def stage(self, image, argv, **kwargs):
        self.calls.append(("stage", argv))
        if argv == ["fail-check"]:
            return SimpleNamespace(returncode=1)
        return SimpleNamespace(returncode=0)

    def make_accessible(self):
        self.calls.append(("make_accessible", []))


class Credentials:
    unavailable = []

    def selection(self, model):
        return {"instanceId": model.sign_in_id, "model": model.model,
                "options": dict(getattr(model, "options", {}))}

    quiesced = False

    def save(self):
        pass

    def settle(self):
        self.quiesced = True

    def hold_all(self, reason):
        self.quiesced = True


class GitHub:
    def __init__(self, publication=None):
        self.publication, self.calls = publication or {"state": "published", "pr_url": "https://github.com/o/r/pull/1"}, 0

    def prepare_publication(self, *args, **kwargs):
        self.calls += 1
        return self.publication


def model(provider="codex"):
    return ModelSelection(provider=provider, sign_in_id=provider, model="test-model")


def task(*, models=None):
    return Task(id="task", name="Task", repo="o/r", prompt="Fix the issue", image_digest="sha256:" + "b" * 64,
                readiness={"ready": True}, models=models or [model()])


def run():
    return Run(id="1" * 32, task_id="task", task_revision=1, source="manual",
               status="running", deadline_at=(datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat())


def projection(status, *, failure=None, request=False, text=None, run_id="t3-1"):
    item = {"runId": run_id, "type": "assistant_message", "text": text or ""}
    items = [item]
    if failure:
        items.append({"runId": run_id, "type": "error", "ordinal": 1, "failure": {"class": failure}})
    return {"runs": [{"id": run_id, "status": status}], "turnItems": items,
            "runtimeRequests": ([{"runId": run_id, "status": "pending"}] if request else [])}


def executor(store=None, *, now=None):
    value = RuntimeExecutor.__new__(RuntimeExecutor)
    value.store = store or Store()
    value.clock = now or (lambda: datetime.now(timezone.utc).timestamp())
    value.sleep = lambda _: None
    value.poll_seconds = 0
    return value
