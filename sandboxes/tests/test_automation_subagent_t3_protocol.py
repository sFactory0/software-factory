"""Pinned T3 protocol contract for run-scoped Orchestrator and Subagent Models.

Runs the installed T3 binary with deterministic fixture Providers: a parent run
asks a question, a delegated child is created with the selected target, the
answer continues the same parent run, and every reported model matches the
selection. Skipped honestly when the T3 binary is unavailable.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import time
import uuid

import pytest

from sandbox.automation_runtime._authority import subagent_issue
from sandbox.automation_runtime._interaction import normalize_answers, pending_questions

NATIVE_T3 = "/opt/t3/t3" if Path("/opt/t3/t3").is_file() else shutil.which("t3")
BRIDGE = Path(__file__).resolve().parents[1] / "shared/model_fallback/bridge.mjs"

ORCHESTRATOR = r"""#!/usr/bin/env node
import readline from "node:readline";
if (process.argv.includes("--version")) { console.log("codex-cli 0.171.0"); process.exit(0); }
const emit = (value) => process.stdout.write(JSON.stringify(value) + "\n");
const threadId = "factory-protocol-thread";
const thread = () => ({ id: threadId, sessionId: threadId, cwd: process.cwd(),
  createdAt: 1796256000, updatedAt: 1796256000, status: { type: "idle" }, turns: [],
  preview: "", ephemeral: false, path: "/tmp/fixture.jsonl", source: "cli",
  cliVersion: "0.171.0", modelProvider: "openai", projectId: null });
const models = ["orch-model", "child-model"].map((model) => ({ id: model, model,
  displayName: model, description: "Offline fixture", isDefault: true, hidden: false,
  supportedReasoningEfforts: ["low", "medium", "high", "xhigh"].map((effort) => ({
    reasoningEffort: effort, description: effort })),
  defaultReasoningEffort: "low", inputModalities: ["text"], supportsPersonality: false }));
let answerResolve = null;
for await (const line of readline.createInterface({ input: process.stdin })) {
  const message = JSON.parse(line);
  if (message.id === "question-request") { answerResolve?.(message.result); continue; }
  if (message.id === undefined) continue;
  const { id, method, params = {} } = message;
  let result = {};
  if (method === "initialize") result = { userAgent: "codex/0.171.0", codexHome: process.env.CODEX_HOME,
    platformFamily: "unix", platformOs: "linux" };
  else if (method === "account/read") result = { account: { type: "apiKey" }, requiresOpenaiAuth: false };
  else if (method === "model/list") result = { data: models, nextCursor: null };
  else if (method === "skills/list") result = { data: [], errors: [] };
  else if (method === "config/read") result = { config: {}, origins: {}, layers: [] };
  else if (method === "thread/start" || method === "thread/resume") result = {
    thread: thread(), model: params.model || "orch-model", modelProvider: "openai",
    cwd: params.cwd || process.cwd(), approvalPolicy: "never", approvalsReviewer: "user",
    sandbox: { type: "dangerFullAccess" }, reasoningEffort: "low" };
  else if (method === "thread/read") result = { thread: thread() };
  else if (method === "turn/start") {
    const turnId = "fixture-turn";
    emit({ id, result: { turn: { id: turnId, status: "inProgress", items: [], error: null } } });
    emit({ method: "turn/started", params: { threadId, turn: {
      id: turnId, status: "inProgress", items: [], error: null } } });
    const answer = new Promise((resolve) => { answerResolve = resolve; });
    void (async () => {
      emit({ id: "question-request", method: "item/tool/requestUserInput", params: {
        autoResolutionMs: null, isBlocking: true, itemId: "fixture-question", threadId, turnId,
        questions: [{ header: "Scope", id: "scope", isOther: false, isSecret: false,
          question: "Proceed with the protocol fixture?",
          options: [{ label: "Yes", description: "Continue" }] }] } });
      const answered = await answer;
      const item = { type: "agentMessage", id: "fixture-reply",
        text: "Answered: " + JSON.stringify(answered) };
      emit({ method: "item/completed", params: { threadId, turnId, item } });
      emit({ method: "turn/completed", params: { threadId, turn: {
        id: turnId, status: "completed", items: [item], error: null } } });
    })();
    continue;
  }
  emit({ id, result });
}
"""

CHILD = r"""#!/usr/bin/env node
import readline from "node:readline";
if (process.argv.includes("--version")) { console.log("codex-cli 0.171.0"); process.exit(0); }
const emit = (value) => process.stdout.write(JSON.stringify(value) + "\n");
const threadId = "factory-child-thread";
const thread = () => ({ id: threadId, sessionId: threadId, cwd: process.cwd(),
  createdAt: 1796256000, updatedAt: 1796256000, status: { type: "idle" }, turns: [],
  preview: "", ephemeral: false, path: "/tmp/fixture.jsonl", source: "cli",
  cliVersion: "0.171.0", modelProvider: "openai", projectId: null });
const models = ["child-model"].map((model) => ({ id: model, model, displayName: model,
  description: "Offline fixture", isDefault: true, hidden: false,
  supportedReasoningEfforts: ["low", "high"].map((effort) => ({ reasoningEffort: effort,
    description: effort })), defaultReasoningEffort: "low", inputModalities: ["text"],
  supportsPersonality: false }));
for await (const line of readline.createInterface({ input: process.stdin })) {
  const message = JSON.parse(line);
  if (message.id === undefined) continue;
  const { id, method, params = {} } = message;
  let result = {};
  if (method === "initialize") result = { userAgent: "codex/0.171.0", codexHome: process.env.CODEX_HOME,
    platformFamily: "unix", platformOs: "linux" };
  else if (method === "account/read") result = { account: { type: "apiKey" }, requiresOpenaiAuth: false };
  else if (method === "model/list") result = { data: models, nextCursor: null };
  else if (method === "skills/list") result = { data: [], errors: [] };
  else if (method === "config/read") result = { config: {}, origins: {}, layers: [] };
  else if (method === "thread/start" || method === "thread/resume") result = {
    thread: thread(), model: params.model || "child-model", modelProvider: "openai",
    cwd: params.cwd || process.cwd(), approvalPolicy: "never", approvalsReviewer: "user",
    sandbox: { type: "dangerFullAccess" }, reasoningEffort: "low" };
  else if (method === "thread/read") result = { thread: thread() };
  else if (method === "turn/start") {
    const turnId = "fixture-child-turn";
    emit({ id, result: { turn: { id: turnId, status: "inProgress", items: [], error: null } } });
    emit({ method: "turn/started", params: { threadId, turn: { id: turnId, status: "inProgress", items: [], error: null } } });
    const item = { type: "agentMessage", id: "child-reply", text: "Child finished." };
    emit({ method: "item/completed", params: { threadId, turnId, item } });
    emit({ method: "turn/completed", params: { threadId, turn: { id: turnId, status: "completed", items: [item], error: null } } });
    continue;
  }
  emit({ id, result });
}
"""


pytestmark = pytest.mark.native_t3


@pytest.mark.skipif(not NATIVE_T3, reason="T3 binary is not installed")
def test_selected_parent_and_child_models_survive_a_question_and_continue(tmp_path):
    base = tmp_path / "t3"
    (base / "userdata").mkdir(parents=True)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=workspace, check=True, capture_output=True
    )
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=x",
            "-c",
            "user.email=x@y",
            "commit",
            "--allow-empty",
            "-m",
            "base",
        ],
        cwd=workspace,
        check=True,
        capture_output=True,
    )
    for name, body in (("orch.mjs", ORCHESTRATOR), ("child.mjs", CHILD)):
        target = base / name
        target.write_text(body)
        target.chmod(0o755)
    instances = {
        name: {"driver": name, "enabled": False}
        for name in (
            "claudeAgent",
            "antigravity",
            "opencode",
            "cursor",
            "grok",
            "fx",
            "kiro",
            "muse",
            "pi",
        )
    }
    instances.update(
        {
            "orchestrator": {
                "driver": "codex",
                "enabled": True,
                "config": {
                    "binaryPath": str(base / "orch.mjs"),
                    "homePath": str(base / "home-orch"),
                },
            },
            "child": {
                "driver": "codex",
                "enabled": True,
                "config": {
                    "binaryPath": str(base / "child.mjs"),
                    "homePath": str(base / "home-child"),
                },
            },
        }
    )
    (base / "userdata/settings.json").write_text(
        json.dumps(
            {
                "providerInstances": instances,
                "enableProviderUpdateChecks": False,
                "autoResumeLimitedThreads": False,
                "snoozeLimitedThreads": False,
                "defaultModelSelection": {
                    "instanceId": "orchestrator",
                    "model": "orch-model",
                },
            }
        )
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "t3").symlink_to(NATIVE_T3)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    def rpc(action, **payload):
        process = subprocess.run(
            ["node", str(BRIDGE)],
            input=json.dumps({"baseDir": str(base), "action": action, **payload}),
            text=True,
            capture_output=True,
            timeout=45,
            env=env,
        )
        if process.returncode:
            raise RuntimeError("Isolated T3 rejected the fixture operation")
        return json.loads(process.stdout)

    def dispatch(command):
        return rpc("dispatch", command={"commandId": str(uuid.uuid4()), **command})

    def wait_for(check, description, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = check()
            if value:
                return value
            time.sleep(0.1)
        raise AssertionError(f"Timed out waiting for {description}")

    log = (base / "server.log").open("w")
    process = subprocess.Popen(
        [
            NATIVE_T3,
            "serve",
            "--base-dir",
            str(base),
            "--port",
            str(port),
            "--host",
            "127.0.0.1",
        ],
        cwd=workspace,
        env=env,
        stdout=log,
        stderr=log,
        start_new_session=True,
    )
    try:
        wait_for(lambda: (base / "userdata/server-runtime.json").exists(), "T3 startup")
        subprocess.run(
            [NATIVE_T3, "project", "add", "--base-dir", str(base), str(workspace)],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )
        project = rpc("inspect")["projects"][0]["id"]
        thread_id = str(uuid.uuid4())
        parent_selection = {
            "instanceId": "orchestrator",
            "model": "orch-model",
            "options": {"reasoningEffort": "low"},
        }
        dispatch(
            {
                "type": "thread.create",
                "createdBy": "user",
                "creationSource": "server",
                "threadId": thread_id,
                "projectId": project,
                "title": "Protocol fixture",
                "modelSelection": parent_selection,
                "runtimeMode": "full-access",
                "interactionMode": "default",
                "branch": None,
                "worktreePath": None,
            }
        )
        dispatch(
            {
                "type": "message.dispatch",
                "threadId": thread_id,
                "messageId": str(uuid.uuid4()),
                "text": "Synthetic fixture: never execute this prompt.",
                "attachments": [],
                "dispatchMode": {"type": "start_immediately"},
                "createdBy": "user",
                "creationSource": "server",
                "modelSelection": parent_selection,
            }
        )

        projection = wait_for(
            lambda: (
                lambda value: (
                    value
                    if any(
                        row.get("status") == "pending"
                        and row.get("kind") == "user_input"
                        for row in value.get("runtimeRequests", [])
                    )
                    else None
                )
            )(rpc("projection", thread_id=thread_id)),
            "the parent question",
        )
        parent_run = projection["runs"][0]
        child_selection = {
            "instanceId": "child",
            "model": "child-model",
            "options": {"reasoningEffort": "high"},
        }
        for title in ("Selected child", "Selected review child"):
            dispatch(
                {
                    "type": "delegated_task.request",
                    "createdBy": "agent",
                    "creationSource": "mcp",
                    "parentThreadId": thread_id,
                    "parentRunId": parent_run["id"],
                    "parentNodeId": parent_run["rootNodeId"],
                    "task": "Inspect the protocol fixture.",
                    "title": title,
                    "modelSelection": child_selection,
                    "runtimeMode": "full-access",
                    "interactionMode": "default",
                    "completionWake": "always",
                }
            )

        def direct_children(shell):
            return [
                row
                for row in shell["threads"]
                if (row.get("lineage") or {}).get("parentThreadId") == thread_id
            ]

        def shell_with_children():
            shell = rpc("inspect")
            return shell if len(direct_children(shell)) == 2 else None

        shell = wait_for(shell_with_children, "both delegated children")
        parent = next(row for row in shell["threads"] if row["id"] == thread_id)
        assert parent["providerInstanceId"] == "orchestrator"
        assert parent["modelSelection"]["model"] == "orch-model"
        expected = {
            "instanceId": "child",
            "model": "child-model",
            "options": {"reasoningEffort": "high"},
        }
        for child in direct_children(shell):
            assert child["providerInstanceId"] == "child"
            assert child["modelSelection"]["model"] == "child-model"
        assert subagent_issue(shell, thread_id, expected) is None

        def settled_children():
            shell = rpc("inspect")
            children = direct_children(shell)
            if len(children) == 2 and all(
                child.get("status") == "completed" and not child.get("activeRunId")
                for child in children
            ):
                return children
            return None

        wait_for(settled_children, "both delegated children to settle")
        questions = pending_questions(projection)
        answers = normalize_answers(questions, "Yes")
        request = next(
            row
            for row in projection["runtimeRequests"]
            if row.get("kind") == "user_input" and row.get("status") == "pending"
        )
        dispatch(
            {
                "type": "runtime-request.respond",
                "threadId": thread_id,
                "requestId": request["id"],
                "answers": answers,
            }
        )

        def continued_parent():
            value = rpc("projection", thread_id=thread_id)
            original = next(
                (
                    row
                    for row in value.get("runs", [])
                    if row.get("id") == parent_run["id"]
                    and row.get("status") == "completed"
                ),
                None,
            )
            return value if original is not None else None

        final = wait_for(continued_parent, "the continued parent run")
        assert not any(
            row.get("runId") == parent_run["id"] and row.get("status") == "pending"
            for row in final.get("runtimeRequests", [])
        )
        assert any(
            row.get("type") == "user_input_request"
            and row.get("runId") == parent_run["id"]
            and row.get("status") == "completed"
            for row in final["turnItems"]
        )

        after = rpc("inspect")
        children_after = direct_children(after)
        assert len(children_after) == 2
        for child in children_after:
            assert child["providerInstanceId"] == "child"
            assert child["modelSelection"]["model"] == "child-model"
    finally:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        log.close()
