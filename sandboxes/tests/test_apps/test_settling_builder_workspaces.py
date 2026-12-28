"""Settling Builder Workspaces before Model Fallback is removed (ADR 0129): pause, settle, delete nothing."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import modal
import pytest

from sandbox.apps import FactoryAppRecord, FactoryStateStore
from sandbox.apps._retire import settle_builder_workspaces
from sandbox.state_cli import main

pytestmark = pytest.mark.slow_sandbox

MUTATING = ("pause", "settle", "sweep")
ALLOWED = ("status", "inspect", *MUTATING)


class FakeSandbox:
    """A running sandbox with a fallback worker (per-thread enrollments) and a T3 server (threads).

    It answers the commands the Factory Backend sends to a sandbox and records each one in ``events``. ``fail`` names
    the steps the sandbox refuses: "pause", "inspect" or "settle". Any other command is recorded as "unexpected".
    """

    def __init__(
        self,
        threads: list[dict[str, Any]] = (),
        enrollments: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.threads = {thread["id"]: dict(thread) for thread in threads}
        self.enrollments = {thread_id: dict(state) for thread_id, state in (enrollments or {}).items()}
        self.events: list[tuple[str, str]] = []
        self.fail: set[str] = set()

    def poll(self):
        return None

    def exec(self, *cmd: str, **_kwargs: Any) -> _Process:
        return _Process(self, cmd)

    def kinds(self) -> list[str]:
        return [kind for kind, _ in self.events]

    def mutations(self) -> list[tuple[str, str]]:
        return [event for event in self.events if event[0] in MUTATING]

    def run(self, cmd: tuple[str, ...], stdin: str) -> tuple[int, str, str]:
        if cmd[0] == "node" and "--input-type=module" in cmd:
            return self._inspect()
        if cmd[:2] == ("node", "-e"):
            return self._settle(json.loads(stdin)["command"]["threadId"])
        if cmd[:2] == ("python3", "-c") and "model_fallback" in cmd[2]:
            return self._worker(json.loads(stdin))
        if cmd[:2] == ("python3", "-c") and "os.kill" in cmd[2]:
            self.events.append(("sweep", cmd[3]))
            return 0, "", ""
        self.events.append(("unexpected", " ".join(cmd[:3])))
        return 1, "", "unexpected command"

    def _inspect(self) -> tuple[int, str, str]:
        self.events.append(("inspect", ""))
        if "inspect" in self.fail:
            return 1, "", "T3 is unreachable"
        snapshot = {"environment_id": "env-1", "server_version": "test", "threads": list(self.threads.values()),
                    "projects": [], "providers": []}
        return 0, json.dumps(snapshot), ""

    def _settle(self, thread_id: str) -> tuple[int, str, str]:
        self.events.append(("settle", thread_id))
        if "settle" in self.fail:
            return 1, "", "T3 refused the command"
        self.threads.setdefault(thread_id, {"id": thread_id})["settledOverride"] = "settled"
        return 0, "", ""

    def _worker(self, request: dict[str, Any]) -> tuple[int, str, str]:
        thread_id = request["thread_id"]
        if request["action"] == "status":
            self.events.append(("status", thread_id))
            return 0, json.dumps(self.enrollments.get(thread_id)), ""
        self.events.append(("pause", thread_id))
        if "pause" in self.fail:
            return 1, "", "worker unreachable"
        state = self.enrollments.get(thread_id)
        if state is not None:
            state["enabled"] = False
        return 0, json.dumps(state), ""


class _Process:
    """The part of a Modal process that exec_in_sandbox reads: stdin, then the exit code and both streams."""

    def __init__(self, sandbox: FakeSandbox, cmd: tuple[str, ...]) -> None:
        self._sandbox = sandbox
        self._cmd = cmd
        self._stdin: list[str] = []
        self._result: tuple[int, str, str] = (1, "", "not run")
        self.stdin = SimpleNamespace(write=self._stdin.append, write_eof=lambda: None, drain=lambda: None)
        self.stdout = SimpleNamespace(read=lambda: self._result[1])
        self.stderr = SimpleNamespace(read=lambda: self._result[2])

    def wait(self) -> int:
        self._result = self._sandbox.run(self._cmd, "".join(self._stdin))
        return self._result[0]


def builder_app(app_id: str, **overrides: Any) -> FactoryAppRecord:
    """A Builder Workspace in its own git worktree, running in sb-1 with its own T3 thread."""
    fields: dict[str, Any] = dict(
        app_id=app_id, slug=app_id, title=f"Builder {app_id}", repo="org/repo", repo_base_path="/root/repo",
        workspace_path=f"/root/.t3/worktrees/repo/{app_id}", dev_port=3001, status="ready",
        sandbox_id="sb-1", thread_id=f"thread-{app_id}",
    )
    fields.update(overrides)
    return FactoryAppRecord(**fields)


def active_thread(thread_id: str) -> dict[str, Any]:
    return {"id": thread_id}


def enrolled(thread_id: str, *, enabled: bool = True) -> dict[str, Any]:
    return {"thread_id": thread_id, "enabled": enabled}


def run_settle(store: FactoryStateStore, sandboxes: dict[str, FakeSandbox]) -> list:
    return settle_builder_workspaces(store, lambda sandbox_id, _profile: sandboxes.get(sandbox_id))


@pytest.fixture
def store(tmp_path) -> FactoryStateStore:
    return FactoryStateStore(root_dir=tmp_path)


class TestSettlingAWorkspace:
    def test_an_enrolled_fallback_is_paused_before_its_thread_settles(self, store):
        sb = FakeSandbox([active_thread("thread-a1")], {"thread-a1": enrolled("thread-a1")})
        store.save_app(builder_app("a1"))

        [result] = run_settle(store, {"sb-1": sb})

        assert (result.outcome, result.fallback) == ("settled", "paused")
        assert sb.enrollments["thread-a1"]["enabled"] is False
        assert sb.kinds().index("pause") < sb.kinds().index("settle")
        assert sb.threads["thread-a1"]["settledOverride"] == "settled"

    def test_an_already_paused_fallback_is_left_untouched(self, store):
        sb = FakeSandbox([active_thread("thread-a1")], {"thread-a1": enrolled("thread-a1", enabled=False)})
        store.save_app(builder_app("a1"))

        [result] = run_settle(store, {"sb-1": sb})

        assert (result.outcome, result.fallback) == ("settled", "already paused")
        assert "pause" not in sb.kinds()
        assert sb.threads["thread-a1"]["settledOverride"] == "settled"

    def test_a_workspace_without_an_enrollment_settles_and_no_worker_is_paused(self, store):
        sb = FakeSandbox([active_thread("thread-a1")])
        store.save_app(builder_app("a1"))

        [result] = run_settle(store, {"sb-1": sb})

        assert (result.outcome, result.fallback) == ("settled", "no enrollment")
        assert "pause" not in sb.kinds()

    def test_every_builder_thread_in_a_running_sandbox_is_settled(self, store):
        sb = FakeSandbox([active_thread("thread-a1"), active_thread("thread-a2")],
                         {"thread-a1": enrolled("thread-a1")})
        store.save_app(builder_app("a1"))
        store.save_app(builder_app("a2"))

        results = run_settle(store, {"sb-1": sb})

        assert {r.app_id: r.outcome for r in results} == {"a1": "settled", "a2": "settled"}
        assert sorted(thread for kind, thread in sb.events if kind == "settle") == ["thread-a1", "thread-a2"]

    def test_an_imported_conversation_settles_without_any_process_sweep(self, store):
        sb = FakeSandbox([active_thread("thread-t3")])
        store.save_app(builder_app("t3", imported=True, workspace_path=None, dev_port=None))

        [result] = run_settle(store, {"sb-1": sb})

        assert result.outcome == "settled"
        assert sb.kinds() == ["status", "inspect", "settle"]


class TestRunningAgain:
    def test_a_second_run_pauses_and_settles_nothing(self, store):
        sb = FakeSandbox([active_thread("thread-a1")], {"thread-a1": enrolled("thread-a1")})
        store.save_app(builder_app("a1"))
        [first] = run_settle(store, {"sb-1": sb})
        mutations_after_first = list(sb.mutations())
        records_after_first = [app.model_dump() for app in store.list_apps()]

        [second] = run_settle(store, {"sb-1": sb})

        assert (first.outcome, first.fallback) == ("settled", "paused")
        assert (second.outcome, second.fallback) == ("already settled", "already paused")
        assert sb.mutations() == mutations_after_first
        assert [app.model_dump() for app in store.list_apps()] == records_after_first

    def test_a_thread_already_settled_in_t3_is_left_alone(self, store):
        settled = {"id": "thread-a1", "settledAt": "2026-12-21T10:00:00Z", "settledOverride": None}
        sb = FakeSandbox([settled])
        store.save_app(builder_app("a1"))

        [result] = run_settle(store, {"sb-1": sb})

        assert result.outcome == "already settled"
        assert "settle" not in sb.kinds()


class TestWhatTheSettleKeeps:
    def test_records_are_unchanged_and_only_the_workspaces_own_worktree_is_swept(self, store):
        sb = FakeSandbox([active_thread("thread-a1")], {"thread-a1": enrolled("thread-a1")})
        store.save_app(builder_app("a1"))
        records_before = [app.model_dump() for app in store.list_apps()]

        run_settle(store, {"sb-1": sb})

        assert [app.model_dump() for app in store.list_apps()] == records_before
        assert set(sb.kinds()) <= set(ALLOWED)
        assert [path for kind, path in sb.events if kind == "sweep"] == ["/root/.t3/worktrees/repo/a1"]

    def test_a_stopped_sandbox_is_skipped_and_never_contacted(self, store):
        store.save_app(builder_app("a1"))

        [result] = run_settle(store, {})

        assert (result.outcome, result.fallback, result.reason) == (
            "skipped", "not checked", "its sandbox is not running")

    @pytest.mark.parametrize(
        ("override", "reason"),
        [({"thread_id": None}, "it has no T3 thread"), ({"sandbox_id": None}, "it never got a sandbox")],
    )
    def test_a_workspace_that_never_reached_a_thread_or_sandbox_is_skipped(self, store, override, reason):
        sb = FakeSandbox([active_thread("thread-a1")], {"thread-a1": enrolled("thread-a1")})
        store.save_app(builder_app("a1", **override))

        [result] = run_settle(store, {"sb-1": sb})

        assert (result.outcome, result.reason) == ("skipped", reason)
        assert sb.events == []

    def test_a_thread_that_t3_no_longer_has_is_skipped(self, store):
        sb = FakeSandbox([])
        store.save_app(builder_app("a1"))

        [result] = run_settle(store, {"sb-1": sb})

        assert (result.outcome, result.reason) == ("skipped", "its T3 thread no longer exists")
        assert sb.mutations() == []


class TestWhenAStepFails:
    def test_a_fallback_that_cannot_be_paused_is_not_settled_while_its_neighbours_are(self, store):
        sb = FakeSandbox([active_thread("thread-a1"), active_thread("thread-a2")], {"thread-a1": enrolled("thread-a1")})
        sb.fail.add("pause")
        store.save_app(builder_app("a1"))
        store.save_app(builder_app("a2"))

        results = {r.app_id: r for r in run_settle(store, {"sb-1": sb})}

        assert (results["a1"].outcome, results["a1"].fallback) == ("failed", "not paused")
        assert "fallback could not be paused" in results["a1"].reason
        assert results["a2"].outcome == "settled"
        assert ("settle", "thread-a1") not in sb.events

    def test_a_refused_settle_is_reported_and_running_again_finishes_it(self, store):
        sb = FakeSandbox([active_thread("thread-a1")], {"thread-a1": enrolled("thread-a1")})
        sb.fail.add("settle")
        store.save_app(builder_app("a1"))

        [first] = run_settle(store, {"sb-1": sb})
        sb.fail.clear()
        [second] = run_settle(store, {"sb-1": sb})

        assert (first.outcome, first.fallback) == ("failed", "paused")
        assert (second.outcome, second.fallback) == ("settled", "already paused")
        assert sb.threads["thread-a1"]["settledOverride"] == "settled"

    def test_an_unreadable_t3_state_settles_nothing_but_still_pauses_the_worker(self, store):
        sb = FakeSandbox([active_thread("thread-a1")], {"thread-a1": enrolled("thread-a1")})
        sb.fail.add("inspect")
        store.save_app(builder_app("a1"))

        [result] = run_settle(store, {"sb-1": sb})

        assert (result.outcome, result.fallback) == ("failed", "paused")
        assert result.reason.startswith("T3 state could not be read")
        assert sb.enrollments["thread-a1"]["enabled"] is False
        assert "settle" not in sb.kinds()


class TestTheStateCommand:
    @pytest.fixture
    def sandbox(self, monkeypatch) -> FakeSandbox:
        """Points the coordinator's Modal lookup at one running fake sandbox."""
        fake = FakeSandbox([active_thread("thread-a1")], {"thread-a1": enrolled("thread-a1")})
        monkeypatch.setattr(modal.Sandbox, "from_id", lambda sandbox_id, **_kwargs: fake)
        return fake

    def test_the_command_settles_a_running_workspace_and_prints_each_outcome(self, tmp_path, sandbox, capsys):
        db_path = tmp_path / "factory.db"
        FactoryStateStore(db_path=db_path).save_app(builder_app("a1"))

        assert main(["settle-builder-workspaces", "--db-path", str(db_path)]) == 0

        lines = capsys.readouterr().out.splitlines()
        assert lines[0].startswith("settled") and "a1" in lines[0] and "fallback: paused" in lines[0]
        assert lines[-1] == "Summary: settled 1, already settled 0, skipped 0, failed 0"
        assert sandbox.enrollments["thread-a1"]["enabled"] is False

    def test_the_command_exits_nonzero_while_a_workspace_is_unsettled(self, tmp_path, sandbox, capsys):
        sandbox.fail.add("settle")
        db_path = tmp_path / "factory.db"
        FactoryStateStore(db_path=db_path).save_app(builder_app("a1"))

        assert main(["settle-builder-workspaces", "--db-path", str(db_path)]) == 1

        assert capsys.readouterr().out.splitlines()[-1] == "Summary: settled 0, already settled 0, skipped 0, failed 1"

    def test_the_command_takes_the_database_option(self, capsys):
        with pytest.raises(SystemExit) as exc:
            main(["settle-builder-workspaces", "--help"])

        assert exc.value.code == 0
        assert "--db-path" in capsys.readouterr().out
