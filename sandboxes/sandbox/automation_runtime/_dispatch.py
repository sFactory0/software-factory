"""Idempotent owner-authorized T3 commands for unattended container execution."""
from ._docker import DockerError
from ._outcome import RuntimeProtocolError
from ._state import request_id


def _stopped_reason(container) -> str | None:
    """Why the container has stopped, or None while it runs or cannot be inspected."""
    try:
        inspected = container.command("inspect", "--format", "{{.State.Status}} {{.State.ExitCode}}", container.name, check=False)
    except Exception:
        return None
    if inspected.returncode:
        return None
    status, _, code = (inspected.stdout or "").strip().partition(" ")
    if status in {"", "created", "running", "restarting", "paused"}:
        return None
    try:
        logs = container.command("logs", "--tail", "20", container.name, check=False)
        tail = ((logs.stdout or "") + (logs.stderr or "")).strip()[-800:]
    except Exception:
        tail = ""
    return f"the container {status} with exit code {code}" + (f": {tail}" if tail else "")


def wait_t3_ready(container, check_fn, remaining_fn, sleep_fn) -> None:
    while True:
        check_fn()
        try:
            container.tool("orchestrator_capabilities")
            return
        except Exception:
            # A container that has already stopped can never answer; fail now with its reason, not at the deadline.
            stopped = _stopped_reason(container)
            if stopped:
                raise DockerError(f"The T3 runtime stopped before it became ready: {stopped}") from None
            if remaining_fn() <= 1:
                raise DockerError("T3 runtime did not become ready before the run deadline") from None
            sleep_fn(min(1, remaining_fn()))


def prepare_branch(container, branch: str, base: str) -> None:
    command = ["git", "-C", "/workspace", "-c", "core.hooksPath=/dev/null", "checkout", "-B", branch, base]
    result = container.command("exec", container.name, *command, check=False)
    if result.returncode:
        raise DockerError("Could not prepare the isolated automation branch")


def ensure_project(container) -> str:
    rows = container.tool("t3_project_list", limit=100).get("projects", [])
    match = next((row for row in rows if row.get("workspaceRoot") == "/workspace"), None)
    if not match:
        container.command("exec", container.name, "t3", "project", "add", "/workspace", "--base-dir", "/state/t3")
        rows = container.tool("t3_project_list", limit=100).get("projects", [])
        match = next((row for row in rows if row.get("workspaceRoot") == "/workspace"), None)
    if not match or not match.get("id"):
        raise RuntimeProtocolError("T3 project registration could not be verified")
    return match["id"]


def dispatch(container, run, index, project, branch, selection, prompt, save):
    thread_id = request_id(run.id, 0, "thread")
    message_id = request_id(run.id, index, "message")
    # Save intent before the command. A restarted worker can safely repeat these IDs.
    save(container, {"thread_id": thread_id, "pending_index": index, "pending_message": message_id, "thread_verified": False})
    container.control(rpc="orchestration.dispatchCommand", payload={
        "type": "thread.create", "commandId": request_id(run.id, 0, "create"),
        "threadId": thread_id, "projectId": project,
        "title": f"Automation {run.task_id} run {run.id[:8]}",
        "modelSelection": selection, "runtimeMode": "full-access", "interactionMode": "default",
        "branch": branch, "worktreePath": None, "createdBy": "user", "creationSource": "server",
    })
    container.control(rpc="orchestration.dispatchCommand", payload={
        "type": "message.dispatch", "commandId": request_id(run.id, index, "dispatch"),
        "threadId": thread_id, "messageId": message_id, "text": prompt,
        "modelSelection": selection, "attachments": [], "createdBy": "user", "creationSource": "server",
        "dispatchMode": {"type": "start_immediately"},
    })
    projection = container.projection(thread_id)
    if projection.get("thread", {}).get("runtimeMode") != "full-access":
        raise RuntimeProtocolError("T3 did not persist the unattended runtime mode")
    # The pinned server associates each run with its triggering message.
    rows = [row for row in projection.get("runs", []) if row.get("userMessageId") == message_id]
    if len(rows) != 1:
        raise RuntimeProtocolError("T3 dispatch could not be reconciled to its message")
    save(container, {"pending_message": None, "active_run_id": rows[0]["id"], "active_index": index, "thread_verified": True})
    return thread_id, rows[0]["id"]


def continue_thread(container, thread_id, message_id, selection, prompt, save):
    """Dispatch one follow-up to an existing T3 thread and reconcile its run.

    Repeating the same deterministic message id after a worker restart is safe:
    T3 deduplicates the command and the projection still holds exactly one run
    whose userMessageId is this message.
    """
    save(container, {"thread_id": thread_id, "pending_message": message_id})
    container.control(rpc="orchestration.dispatchCommand", payload={
        "type": "message.dispatch", "commandId": message_id,
        "threadId": thread_id, "messageId": message_id, "text": prompt,
        "modelSelection": selection, "attachments": [], "createdBy": "user",
        "creationSource": "server", "dispatchMode": {"type": "start_immediately"},
    })
    projection = container.projection(thread_id)
    if projection.get("thread", {}).get("runtimeMode") != "full-access":
        raise RuntimeProtocolError("T3 did not persist the unattended runtime mode")
    rows = [row for row in projection.get("runs", []) if row.get("userMessageId") == message_id]
    if len(rows) != 1:
        raise RuntimeProtocolError("T3 continuation could not be reconciled to its message")
    save(container, {"pending_message": None, "active_run_id": rows[0]["id"], "thread_verified": True})
    return rows[0]["id"]
