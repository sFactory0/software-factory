"""Grill with Docs makes the thread's first message invoke the workspace's grill-with-docs skill."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock

from sandbox.apps import (
    CreateAppPayload,
    FactoryAppRecord,
    FactoryStateStore,
    LaunchCoordinator,
    build_initial_thread_prompt,
)
from sandbox.apps._models import build_factory_app_record
from sandbox.apps._worktree_t3 import start_worktree_thread_for_repo
from sandbox.core import LaunchResponse

from .multi_app_sandbox import MultiAppFakeSandbox
import pytest

pytestmark = pytest.mark.slow_sandbox

MENTION = "$grill-with-docs"


def _prompt(raw: str, **kwargs) -> str:
    return build_initial_thread_prompt(raw, template="nextjs", app_dir="/root/app", dev_port=3001, **kwargs)


class TestThePrompt(unittest.TestCase):
    def test_the_mention_comes_first_and_the_prompt_is_otherwise_unchanged(self):
        self.assertEqual(_prompt("Fix auth", web_app=False, grill_with_docs=True), f"{MENTION} Fix auth")
        self.assertEqual(_prompt("  Fix auth \n", web_app=False, grill_with_docs=True), f"{MENTION} Fix auth")

    def test_it_composes_with_the_run_app_instructions(self):
        plain = _prompt("Fix auth", web_app=True, repo="org/app")
        grilled = _prompt("Fix auth", web_app=True, repo="org/app", grill_with_docs=True)
        self.assertEqual(grilled, f"{MENTION} {plain}")
        self.assertTrue(grilled.startswith(f"{MENTION} Fix auth\n\nOnce done"))

    def test_it_is_off_unless_asked(self):
        self.assertEqual(_prompt("Fix auth", web_app=False), "Fix auth")
        self.assertNotIn(MENTION, _prompt("Fix auth", web_app=True))

    def test_with_no_prompt_there_is_nothing_to_grill(self):
        self.assertEqual(_prompt("", web_app=False, grill_with_docs=True), "")
        self.assertEqual(_prompt("   ", web_app=False, grill_with_docs=True), "")
        run_app_only = _prompt("", web_app=True, repo="org/app", grill_with_docs=True)
        self.assertNotIn(MENTION, run_app_only)
        self.assertIn("run-app", run_app_only)


class TestTheOption(unittest.TestCase):
    def test_the_api_is_opt_in_so_existing_callers_keep_their_prompts(self):
        self.assertFalse(CreateAppPayload(prompt="Build CRM").grill_with_docs)
        self.assertTrue(CreateAppPayload(prompt="Build CRM", grill_with_docs=True).grill_with_docs)

    def test_the_choice_is_recorded_on_the_app(self):
        for choice in (True, False):
            app = build_factory_app_record(
                CreateAppPayload(prompt="Build CRM", grill_with_docs=choice), app_id="a1", request_id="r1", repo_full=None
            )
            self.assertEqual(app.grill_with_docs, choice)

    def test_an_app_saved_before_the_option_existed_is_not_grilled(self):
        legacy = {"app_id": "a1", "slug": "old", "title": "Old", "prompt": "Build CRM"}
        self.assertFalse(FactoryAppRecord.model_validate(legacy).grill_with_docs)


class ScriptedSandbox:
    """Returns canned stdout per command and keeps each command's stdin."""

    def __init__(self, outputs: dict[tuple[str, ...], str]) -> None:
        self.outputs = outputs
        self.calls: list[tuple[tuple[str, ...], str | None]] = []

    def poll(self):
        return None

    def exec(self, *cmd: str, **_kwargs):
        proc = MagicMock()
        chunks: list[str] = []
        proc.stdin.write.side_effect = chunks.append
        proc.wait.side_effect = lambda: self.calls.append((cmd, "".join(chunks) or None)) or 0
        proc.stdout.read.return_value = next((out for prefix, out in self.outputs.items() if cmd[: len(prefix)] == prefix), "")
        proc.stderr.read.return_value = ""
        return proc

    def stdin_of(self, *prefix: str) -> str | None:
        return next(stdin for cmd, stdin in self.calls if cmd[: len(prefix)] == prefix)


class TestTheThreadsFirstMessage(unittest.TestCase):
    def test_a_scratch_workspace_starts_its_thread_with_the_mention(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            sb = MultiAppFakeSandbox("sb-1")
            response = LaunchResponse(sandbox_id="sb-1", app_name="b", sandbox_name="b-1", t3_url="https://sb-1-3775.w.modal.host")
            coord = LaunchCoordinator(
                store=FactoryStateStore(root_dir=Path(tmpdir)), launch_fn=MagicMock(return_value=(sb, response)),
                sandbox_from_id_fn=lambda _sid, **_kw: sb, env={}, sandbox_wait_timeout_secs=10.0, sandbox_poll_interval_secs=0.02,
            )

            _, launch = coord.create_and_dispatch(CreateAppPayload(
                prompt="Build CRM", web_app=False, grill_with_docs=True,
                provider="antigravity", model="gemini-helium",
            ))
            result = coord.execute_launch_request(launch.request_id)

            self.assertEqual(result.request.status, "ready")
            self.assertTrue(result.app.grill_with_docs)
            started = next(stdin for cmd, stdin in sb.calls if cmd[:3] == ("t3", "thread", "start"))
            self.assertEqual(started, f"{MENTION} Build CRM")

    def test_a_repository_worktree_thread_is_sent_the_mention(self):
        launched = json.dumps({"threadId": "t-1", "projectId": "p-1", "worktreePath": "/root/.t3/worktrees/repo/wt", "branch": "sf/x"})
        sb = ScriptedSandbox({("node", "-e"): launched})
        app = FactoryAppRecord(
            app_id="a1", slug="repo", title="Repo", prompt="Refactor auth", repo="org/repo", web_app=False, grill_with_docs=True
        )

        thread_id, _, worktree, _ = start_worktree_thread_for_repo(
            sb, app, "/root/repo", added_project_id="p-1", existing_threads=[], instance_id="antigravity",
            model="gemini-helium", thought_level=None,
        )

        self.assertEqual((thread_id, worktree), ("t-1", "/root/.t3/worktrees/repo/wt"))
        self.assertEqual(sb.stdin_of("t3", "thread", "send"), f"{MENTION} Refactor auth")

    def test_opening_a_repository_without_a_prompt_sends_no_message(self):
        launched = json.dumps({"threadId": "t-1", "projectId": "p-1", "worktreePath": "/root/.t3/worktrees/repo/wt", "branch": "sf/x"})
        sb = ScriptedSandbox({("node", "-e"): launched})
        app = FactoryAppRecord(app_id="a1", slug="repo", title="Repo", repo="org/repo", web_app=False, grill_with_docs=True)

        start_worktree_thread_for_repo(
            sb, app, "/root/repo", added_project_id="p-1", existing_threads=[], instance_id="antigravity",
            model="gemini-helium", thought_level=None,
        )

        self.assertFalse(any(cmd[:3] == ("t3", "thread", "send") for cmd, _ in sb.calls))


if __name__ == "__main__":
    unittest.main()
