"""Exercise the installed T3 protocol in an isolated server with non-executing providers."""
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

NATIVE_T3 = "/opt/t3/t3" if Path("/opt/t3/t3").is_file() else shutil.which("t3")
BRIDGE = Path(__file__).resolve().parents[1] / "shared/model_fallback/bridge.mjs"


pytestmark = pytest.mark.native_t3


@pytest.mark.skipif(not NATIVE_T3, reason="T3 binary is not installed")
def test_quota_continuation_handoff_reset_cancellation_and_idempotency(tmp_path):
    base = tmp_path / "t3"
    (base / "userdata").mkdir(parents=True)
    instances = {name: {"driver": name, "enabled": False, "binaryPath": "/bin/false"} for name in
                 ("codex", "claudeAgent", "antigravity", "opencode", "cursor", "grok", "fx", "kiro", "muse", "pi")}
    instances.update({
        "source": {"driver": "codex", "enabled": True, "binaryPath": "/bin/false", "homePath": str(tmp_path / "codex")},
        "target": {"driver": "claudeAgent", "enabled": True, "binaryPath": "/bin/false", "homePath": str(tmp_path / "claude")},
    })
    (base / "userdata/settings.json").write_text(json.dumps({
        "providerInstances": instances, "enableProviderUpdateChecks": False,
        "autoResumeLimitedThreads": False, "snoozeLimitedThreads": False,
    }))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    # Bypass any deployment wrapper; every CLI operation stays in this isolated data directory.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "t3").symlink_to(NATIVE_T3)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    def rpc(action, **payload):
        process = subprocess.run(["node", str(BRIDGE)], input=json.dumps({"baseDir": str(base), "action": action, **payload}),
                                 text=True, capture_output=True, timeout=45, env=env)
        if process.returncode:
            raise RuntimeError("Isolated T3 rejected the fixture operation")
        return json.loads(process.stdout)

    def dispatch(command):
        return rpc("dispatch", command={"commandId": str(uuid.uuid4()), **command})

    with (tmp_path / "server.log").open("w") as log:
        process = subprocess.Popen([NATIVE_T3, "serve", "--base-dir", str(base), "--port", str(port), "--host", "127.0.0.1"],
                                   cwd=workspace, env=env, stdout=log, stderr=log, start_new_session=True)
        try:
            deadline = time.monotonic() + 20
            while not (base / "userdata/server-runtime.json").exists():
                assert process.poll() is None, "Isolated T3 failed to start"
                assert time.monotonic() < deadline, "Isolated T3 startup timed out"
                time.sleep(0.1)
            subprocess.run([NATIVE_T3, "project", "add", "--base-dir", str(base), str(workspace)],
                           check=True, capture_output=True, text=True, timeout=30, env=env)
            project = rpc("inspect")["projects"][0]["id"]
            thread_id = str(uuid.uuid4())
            dispatch({"type": "thread.create", "createdBy": "user", "creationSource": "web", "threadId": thread_id,
                      "projectId": project, "title": "Fallback protocol fixture", "modelSelection": {
                          "instanceId": "source", "model": "gpt-6.1-sol"}, "runtimeMode": "approval-required",
                      "interactionMode": "default", "branch": None, "worktreePath": None})
            dispatch({"type": "message.dispatch", "threadId": thread_id, "messageId": str(uuid.uuid4()),
                      "text": "Synthetic fixture: never execute this prompt.", "attachments": [],
                      "dispatchMode": {"type": "defer_start", "workspaceStrategy": {"type": "root"}},
                      "createdBy": "user", "creationSource": "web"})
            run = rpc("projection", thread_id=thread_id)["runs"][-1]
            assert run["status"] == "preparing"
            reset = "2099-01-01T00:00:00Z"
            dispatch({"type": "prepared-run.fail", "threadId": thread_id, "runId": run["id"], "failure": {
                "class": "usage_limit", "message": "Synthetic quota failure", "code": None, "retryable": False, "resetAt": reset}})
            limited = rpc("inspect")["threads"][0]
            assert limited["status"] == "failed" and limited["lastErrorClass"] == "usage_limit"
            dispatch({"type": "thread.metadata.update", "threadId": thread_id, "limitRecovery": {
                "runId": run["id"], "resetAt": reset, "autoResume": True}})
            cancel_id = str(uuid.uuid4())
            dispatch({"type": "thread.metadata.update", "commandId": cancel_id, "threadId": thread_id,
                      "limitRecovery": {"runId": run["id"], "resetAt": reset, "autoResume": False}})
            recovery = rpc("inspect")["threads"][0]["limitRecovery"]
            assert recovery["autoResume"] is False and recovery["requestId"] == cancel_id
            message_id = str(uuid.uuid4())
            continuation = {"type": "message.dispatch", "threadId": thread_id, "commandId": str(uuid.uuid4()),
                            "messageId": message_id, "manualContinuationOfRunId": run["id"],
                            "modelSelection": {"instanceId": "target", "model": "claude-sonnet-5-5"},
                            "text": "", "attachments": [], "dispatchMode": {"type": "start_immediately"},
                            "createdBy": "agent", "creationSource": "server"}
            dispatch(continuation)
            projection = rpc("projection", thread_id=thread_id)
            successor = next(r for r in projection["runs"] if r["userMessageId"] == message_id)
            assert successor["providerInstanceId"] == "target"
            assert successor["manualContinuationOfRunId"] == run["id"]
            assert projection["thread"]["runtimeMode"] == "approval-required"
            assert projection["thread"]["modelSelection"]["instanceId"] == "target"
            assert any(t["type"] == "provider_handoff" for t in projection["contextTransfers"])
            dispatch(continuation)
            projection = rpc("projection", thread_id=thread_id)
            assert sum(r["userMessageId"] == message_id for r in projection["runs"]) == 1
            with pytest.raises(RuntimeError):
                dispatch({**continuation, "commandId": str(uuid.uuid4()), "messageId": str(uuid.uuid4())})
        finally:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
