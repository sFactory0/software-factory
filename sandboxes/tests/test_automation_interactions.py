"""Durable input answer state transitions through the SQLite repository."""

import pytest
from datetime import datetime, timezone

from sandbox.automations import AutomationConflict, AutomationStore, Task


def test_answer_queues_same_run_once_and_keeps_answer_across_store_restart(tmp_path):
    path = tmp_path / "factory.db"
    store = AutomationStore(path)
    task = Task(id="task", name="Task", repo="org/repo", prompt="Do work")
    store.create_task(task)
    run = store.create_run(task, "manual")
    store.update_run(run.id, status="awaiting_input", thread_id="same-thread",
                     remaining_seconds=120, pending_inputs=[{"id": "request-1", "question_id": "q-1",
                     "question": "Which branch?", "state": "pending"}])

    resumed = store.answer_waiting_run(run.id, "request-1", {"q-1": "release"})
    assert resumed.status == "queued" and resumed.continue_pending
    assert resumed.thread_id == "same-thread" and resumed.remaining_seconds == 120
    assert resumed.input_answers[0]["answers"] == {"q-1": "release"}
    assert resumed.pending_inputs[0]["state"] == "answered"
    with pytest.raises(AutomationConflict, match="not awaiting input"):
        store.answer_waiting_run(run.id, "request-1", {"q-1": "duplicate"})

    reopened_store = AutomationStore(path, clock=lambda: 1000)
    reopened = reopened_store.get_run(run.id)
    assert reopened.input_answers == resumed.input_answers
    assert reopened.continue_pending and reopened.status == "queued"
    claimed = reopened_store.claim_worker_run(run.id, "worker", datetime(2026, 12, 5, tzinfo=timezone.utc))
    assert claimed is not None
    continued, _fence = claimed
    assert continued.status == "preparing" and continued.remaining_seconds is None
    deadline = datetime.fromisoformat(continued.deadline_at)
    assert (deadline - datetime(2026, 12, 5, tzinfo=timezone.utc)).total_seconds() == 120
