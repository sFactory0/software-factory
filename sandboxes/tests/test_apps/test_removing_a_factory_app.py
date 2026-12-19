"""Removing a Factory App settles its T3 thread and deletes nothing the sandbox shares."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock

import pytest

from sandbox.apps import FactoryAppRecord, FactoryStateStore, LaunchCoordinator
from sandbox.apps._retire import owned_directory, retire_app_workspace
from sandbox.apps._thread_rpc import settle_thread

pytestmark = pytest.mark.slow_sandbox


class RecordingSandbox:
    """A running sandbox that records every command with its stdin, and fails the ones `failing` names."""

    def __init__(self, failing: tuple[str, ...] = ()) -> None:
        self.calls: list[tuple[tuple[str, ...], str | None]] = []
        self.failing = failing

    def poll(self):
        return None

    def exec(self, *cmd: str, **_kwargs):
        proc = MagicMock()
        chunks: list[str] = []
        proc.stdin.write.side_effect = chunks.append
        fails = cmd[0] in self.failing

        def _wait() -> int:
            self.calls.append((cmd, "".join(chunks) or None))
            return 1 if fails else 0

        proc.wait.side_effect = _wait
        proc.stdout.read.return_value = ""
        proc.stderr.read.return_value = "T3 is unreachable" if fails else ""
        return proc

    def commands(self) -> list[str]:
        return [" ".join(cmd) for cmd, _ in self.calls]

    def settle_requests(self) -> list[dict]:
        requests = [json.loads(stdin) for cmd, stdin in self.calls if cmd[:2] == ("node", "-e") and stdin]
        return [r["command"] for r in requests if r["command"]["type"] == "thread.settle"]

    def process_sweeps(self) -> list[tuple[str, ...]]:
        return [cmd[3:] for cmd, _ in self.calls if cmd[:2] == ("python3", "-c")]


def repo_app(app_id: str, **overrides) -> FactoryAppRecord:
    fields = dict(
        app_id=app_id, slug=f"repo-{app_id}", title=app_id, repo="org/repo", repo_base_path="/root/repo",
        workspace_path=f"/root/.t3/worktrees/repo/{app_id}", thread_id=f"thread-{app_id}", dev_port=3001,
        status="ready", sandbox_id="sb-1",
    )
    fields.update(overrides)
    return FactoryAppRecord(**fields)


def scratch_app(app_id: str, **overrides) -> FactoryAppRecord:
    fields = dict(
        app_id=app_id, slug="my-scratch", title=app_id, workspace_path="/root/my-scratch",
        thread_id=f"thread-{app_id}", status="ready", sandbox_id="sb-1",
    )
    fields.update(overrides)
    return FactoryAppRecord(**fields)


class _Fixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = FactoryStateStore(root_dir=Path(self._tmp.name))
        self.sb = RecordingSandbox()
        self.coord = LaunchCoordinator(store=self.store, sandbox_from_id_fn=lambda _sid, **_kw: self.sb, env={})

    def assertNothingDeleted(self):
        for command in self.sb.commands():
            self.assertNotIn("worktree remove", command)
            self.assertNotIn("project remove", command)
            self.assertFalse(command.startswith("rm "), command)


class TestDeletingAFactoryApp(_Fixture):
    def test_the_last_app_of_a_repository_leaves_the_repository_worktree_and_project_alone(self):
        self.store.save_app(repo_app("a1"))

        self.assertTrue(self.coord.delete_factory_app("a1"))

        self.assertNothingDeleted()
        self.assertIsNone(self.store.get_app("a1"))

    def test_it_settles_that_apps_thread_and_no_other(self):
        self.store.save_app(repo_app("a1"))
        self.store.save_app(repo_app("a2"))

        self.coord.delete_factory_app("a1")

        settles = self.sb.settle_requests()
        self.assertEqual([(c["type"], c["threadId"]) for c in settles], [("thread.settle", "thread-a1")])
        self.assertTrue(settles[0]["commandId"])
        self.assertIsNotNone(self.store.get_app("a2"))

    def test_a_scratch_workspace_keeps_its_directory_and_project_too(self):
        self.store.save_app(scratch_app("s1"))

        self.coord.delete_factory_app("s1")

        self.assertNothingDeleted()
        self.assertEqual([c["threadId"] for c in self.sb.settle_requests()], ["thread-s1"])

    def test_it_stops_only_the_processes_of_that_apps_own_directory_and_port(self):
        self.store.save_app(repo_app("a1"))

        self.coord.delete_factory_app("a1")

        self.assertEqual(self.sb.process_sweeps(), [("/root/.t3/worktrees/repo/a1", "3001")])

    def test_a_repository_app_without_a_worktree_never_sweeps_the_shared_checkout(self):
        self.store.save_app(repo_app("a1", workspace_path=None, thread_id=None, dev_port=None))

        self.coord.delete_factory_app("a1")

        self.assertEqual(self.sb.process_sweeps(), [])
        self.assertEqual(self.sb.settle_requests(), [])
        self.assertIsNone(self.store.get_app("a1"))

    def test_an_app_that_never_got_a_thread_has_nothing_to_settle(self):
        self.store.save_app(scratch_app("s1", thread_id=None))

        self.coord.delete_factory_app("s1")

        self.assertEqual(self.sb.settle_requests(), [])

    def test_a_stuck_t3_server_never_traps_the_card(self):
        self.sb.failing = ("node",)
        self.store.save_app(repo_app("a1"))

        with self.assertLogs("sandbox.apps._retire", level="WARNING") as logs:
            self.assertTrue(self.coord.delete_factory_app("a1"))

        self.assertIn("Could not settle T3 thread thread-a1", logs.output[0])
        self.assertIn("T3 is unreachable", logs.output[0])
        self.assertIsNone(self.store.get_app("a1"))

    def test_a_failed_process_sweep_still_settles_the_thread(self):
        self.sb.failing = ("python3",)
        self.store.save_app(scratch_app("s1"))

        self.assertTrue(self.coord.delete_factory_app("s1"))

        self.assertEqual([c["threadId"] for c in self.sb.settle_requests()], ["thread-s1"])

    def test_a_stopped_sandbox_just_loses_its_card(self):
        self.sb.poll = lambda: 137
        self.store.save_app(repo_app("a1"))

        self.assertTrue(self.coord.delete_factory_app("a1"))

        self.assertEqual(self.sb.calls, [])
        self.assertIsNone(self.store.get_app("a1"))

    def test_an_unknown_app_is_not_found(self):
        self.assertFalse(self.coord.delete_factory_app("missing"))


class TestRelaunchingAFactoryApp(_Fixture):
    def test_a_relaunch_keeps_the_thread_and_deletes_nothing(self):
        self.store.save_app(repo_app("a1", status="failed"))
        self.store.save_app(repo_app("a2"))

        self.coord.relaunch_factory_app("a1", resume=False)

        self.assertNothingDeleted()
        self.assertEqual(self.sb.settle_requests(), [])
        self.assertEqual(self.sb.process_sweeps(), [("/root/.t3/worktrees/repo/a1", "3001")])

    def test_a_scratch_relaunch_keeps_its_directory(self):
        self.store.save_app(scratch_app("s1", status="failed", dev_port=3002))

        self.coord.relaunch_factory_app("s1", resume=False)

        self.assertNothingDeleted()
        self.assertEqual(self.sb.process_sweeps(), [("/root/my-scratch", "3002")])


class TestWhatAnAppOwns(unittest.TestCase):
    def test_a_worktree_or_scratch_directory_is_owned(self):
        self.assertEqual(owned_directory(repo_app("a1")), "/root/.t3/worktrees/repo/a1")
        self.assertEqual(owned_directory(scratch_app("s1")), "/root/my-scratch")
        self.assertEqual(owned_directory(scratch_app("s1", workspace_path=None)), "/root/my-scratch")

    def test_the_shared_checkout_is_never_owned(self):
        self.assertIsNone(owned_directory(repo_app("a1", workspace_path="/root/repo")))
        self.assertIsNone(owned_directory(repo_app("a1", workspace_path="/root/repo/")))
        self.assertIsNone(owned_directory(repo_app("a1", workspace_path=None)))

    def test_paths_outside_root_are_refused(self):
        self.assertIsNone(owned_directory(scratch_app("s1", workspace_path="/etc")))
        self.assertIsNone(owned_directory(scratch_app("s1", workspace_path="/root")))

    def test_retiring_without_settling_never_touches_the_thread(self):
        sb = RecordingSandbox()
        retire_app_workspace(sb, repo_app("a1"), settle_thread_too=False)
        self.assertEqual(sb.settle_requests(), [])


class TestSettlingAThread(unittest.TestCase):
    def test_the_command_carries_the_thread_id_and_a_fresh_command_id(self):
        sb = RecordingSandbox()
        settle_thread(sb, "thread-1")
        settle_thread(sb, "thread-1")

        first, second = sb.settle_requests()
        self.assertEqual((first["type"], first["threadId"]), ("thread.settle", "thread-1"))
        self.assertNotEqual(first["commandId"], second["commandId"])
        self.assertEqual(json.loads(sb.calls[0][1])["baseDir"], "/root/.t3")

    def test_a_refused_command_raises_with_the_servers_reason(self):
        with self.assertRaisesRegex(RuntimeError, "T3 is unreachable"):
            settle_thread(RecordingSandbox(failing=("node",)), "thread-1")


if __name__ == "__main__":
    unittest.main()
