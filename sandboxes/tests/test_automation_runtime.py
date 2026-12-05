"""Fallback decisions use one run's structured failures, never display text."""

import pytest

from sandbox.automation_runtime import RuntimeProtocolError, inspect_attempt
from sandbox.automation_runtime._interaction import pending_questions, normalize_answers, dispatch_answer


def projection(status="failed", failure_class="usage_limit"):
    return {"runs": [{"id": "current", "status": status}], "runtimeRequests": [],
            "turnItems": [{"runId": "current", "type": "error", "ordinal": 1,
                           "failure": {"class": failure_class, "code": "fixture",
                                       "message": "Usage limit reached (429)"}}]}


def test_only_typed_failed_quota_allows_fallback():
    outcome = inspect_attempt(projection(), "current")
    assert outcome.terminal and outcome.quota_exhausted
    assert outcome.failure_code == "fixture"


@pytest.mark.parametrize("failure_class", [None, "provider_error", "authentication", "rate_limit", "tool_error"])
def test_error_text_does_not_authorize_fallback(failure_class):
    assert not inspect_attempt(projection(failure_class=failure_class), "current").quota_exhausted


@pytest.mark.parametrize("status", ["queued", "preparing", "starting", "running", "waiting", "completed",
                                    "interrupted", "cancelled", "rolled_back"])
def test_nonfailed_status_never_authorizes_fallback(status):
    assert not inspect_attempt(projection(status), "current").quota_exhausted


def test_previous_attempt_quota_is_not_attributed_to_current_attempt():
    data = projection(failure_class="provider_error")
    data["turnItems"].append({"runId": "previous", "ordinal": 100, "type": "error",
                              "failure": {"class": "usage_limit"}})
    assert not inspect_attempt(data, "current").quota_exhausted


def test_later_failure_supersedes_earlier_quota_failure_in_same_run():
    data = projection()
    data["turnItems"].insert(0, {"runId": "current", "ordinal": 5, "type": "error",
                                "failure": {"class": "provider_error"}})
    assert not inspect_attempt(data, "current").quota_exhausted


def test_unanswered_runtime_request_prevents_automatic_fallback():
    data = projection()
    data["runtimeRequests"] = [{"runId": "current", "status": "pending"}]
    outcome = inspect_attempt(data, "current")
    assert outcome.needs_input and not outcome.quota_exhausted


def test_pinned_t3_user_input_projection_and_answer_rpc_contract():
    data = {"runtimeRequests": [{"id": "req-1", "kind": "user_input", "status": "pending"}],
            "turnItems": [{"type": "user_input_request", "requestId": "req-1",
                           "questions": [{"id": "q-1", "header": "Target", "question": "Which branch?",
                                          "options": [{"label": "main", "description": "Default", "value": "main"}]}]}]}
    questions = pending_questions(data)
    assert questions[0]["id"] == "req-1" and questions[0]["question_id"] == "q-1"
    assert questions[0]["header"] == "Target" and questions[0]["options"][0]["value"] == "main"
    assert normalize_answers(questions, "main") == {"q-1": "main"}

    class Container:
        def control(self, **request):
            self.request = request

    container = Container()
    dispatch_answer(container, type("Run", (), {"id": "a" * 32})(), "thread-1", "req-1", {"q-1": "main"}, 0)
    payload = container.request["payload"]
    assert payload["type"] == "runtime-request.respond"
    assert payload["threadId"] == "thread-1" and payload["requestId"] == "req-1"
    assert payload["answers"] == {"q-1": "main"}


@pytest.mark.parametrize("malformation", ["missing_records", "unknown_run", "duplicate_run", "unknown_status",
                                          "invalid_row", "invalid_failure", "invalid_class", "invalid_ordinal"])
def test_unsupported_projection_fails_closed(malformation):
    data = projection()
    if malformation == "missing_records":
        data.pop("turnItems")
    elif malformation == "unknown_run":
        data["runs"] = []
    elif malformation == "duplicate_run":
        data["runs"] *= 2
    elif malformation == "unknown_status":
        data["runs"][0]["status"] = "new_upstream_status"
    elif malformation == "invalid_row":
        data["turnItems"] = [None]
    elif malformation == "invalid_failure":
        data["turnItems"][0]["failure"] = "Usage limit"
    elif malformation == "invalid_class":
        data["turnItems"][0]["failure"]["class"] = ["usage_limit"]
    else:
        data["turnItems"][0]["ordinal"] = "first"
    with pytest.raises(RuntimeProtocolError):
        inspect_attempt(data, "current")
