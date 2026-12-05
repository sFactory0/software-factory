"""T3 runtime question projection and the pinned answer RPC contract."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ._outcome import RuntimeProtocolError
from ._state import request_id


def pending_questions(projection: dict[str, Any]) -> list[dict[str, Any]]:
    """Project live user questions from T3's turn items, retaining its question shape."""
    requests = {
        str(row.get("id")): row
        for row in projection.get("runtimeRequests", [])
        if isinstance(row, dict) and row.get("status") == "pending" and row.get("kind") == "user_input"
    }
    questions = []
    for item in projection.get("turnItems", []):
        if not isinstance(item, dict) or item.get("type") != "user_input_request":
            continue
        request_id_value = item.get("requestId")
        if str(request_id_value) not in requests:
            continue
        for question in item.get("questions", []):
            if not isinstance(question, dict) or not question.get("id") or not question.get("question"):
                raise RuntimeProtocolError("T3 returned a malformed user input question")
            questions.append({"id": str(request_id_value), "question_id": question["id"],
                              "kind": "user_input", **{key: val for key, val in question.items() if key != "id"},
                              "state": "pending"})
    return questions


def dispatch_answer(container: Any, run: Any, thread_id: str, request_id_value: str,
                    answers: dict[str, Any], answer_index: int) -> None:
    """Answer a pinned T3 request with keyed answers via orchestration v2 RPC."""
    container.control(rpc="orchestration.dispatchCommand", payload={
        "type": "runtime-request.respond",
        "commandId": request_id(run.id, answer_index, "input-answer"),
        "threadId": thread_id,
        "requestId": request_id_value,
        "answers": answers,
    })


def dispatch_pending_answer(container: Any, run: Any, meta: dict[str, Any]) -> bool:
    """Idempotently deliver the latest persisted answer and request recovery mode."""
    answers = next((row for row in reversed(run.input_answers)
                    if any(item.get("id") == row.get("request_id") for item in run.pending_inputs)), None)
    thread_id = meta.get("thread_id")
    if not answers or not thread_id:
        raise RuntimeProtocolError("Saved input answer cannot be reconciled to its T3 thread")
    dispatch_answer(container, run, thread_id, answers["request_id"], answers["answers"],
                    len(run.input_answers) - 1)
    return True


def pause_run(executor: Any, container: Any, run: Any, fence: int, credentials: Any,
              questions: list[dict[str, Any]]) -> dict[str, Any]:
    """Stop and remove the disposable runtime while preserving its mounted state."""
    executor._quiesce(container, credentials)
    container.remove()
    since = datetime.now(timezone.utc).isoformat()
    remaining = max(0.0, executor._deadline(run) - executor.clock())
    executor._persist(run, fence, status="awaiting_input", finished_at=None,
                      pending_inputs=questions, awaiting_input_since=since,
                      remaining_seconds=remaining, continue_pending=False)
    return {"status": "awaiting_input", "finished_at": None,
            "pending_inputs": questions, "awaiting_input_since": since,
            "remaining_seconds": remaining, "continue_pending": False}


def normalize_answers(question_rows: list[dict[str, Any]], value: Any) -> dict[str, Any]:
    """Map dashboard text or structured question answers to T3's answer object."""
    if isinstance(value, str):
        required = [row for row in question_rows if row.get("required") is not False]
        if len(required) != 1:
            raise ValueError("Provide answers keyed by question id for this request")
        return {str(required[0].get("question_id", required[0]["id"])): value}
    if not isinstance(value, dict) or not value:
        raise ValueError("Answers must be a non-empty string or object")
    ids = {str(row.get("question_id", row.get("id"))) for row in question_rows}
    if not set(value).issubset(ids):
        raise ValueError("Answer contains an unknown question id")
    return value
