"""Agent Feedback validation (contract section 2): strict shape, field rules and boundaries, the secret screen,
and the twenty-report limit. Every refused batch persists nothing."""

from __future__ import annotations

import pytest

from test_agent_feedback_support import (
    PR_URL_300,
    SECRET_SHAPES,
    clients,
    count_rows,
    feedback_token,
    provenance_body,
    report_body,
    submit,
)


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"reports": [], "extra": True}, id="unknown-batch-field"),
        pytest.param({"reports": [report_body(1, severity="high")]}, id="unknown-report-field"),
        pytest.param({"reports": [provenance_body(report_body(1), severity="high")]}, id="unknown-provenance-field"),
        pytest.param({"reports": [{k: v for k, v in report_body(1).items() if k != "impact"}]}, id="missing-impact"),
    ],
)
def test_unknown_or_missing_fields_are_422(clients, feedback_token, tmp_path, body):
    _, sandbox = clients

    response = sandbox.post(
        "/api/agent-feedback/submissions", json=body, headers={"Authorization": f"Bearer {feedback_token}"}
    )

    assert response.status_code == 422, response.text
    assert count_rows(tmp_path, "agent_feedback_reports") == 0


def test_a_provenance_without_an_implementation_summary_is_422(clients, feedback_token):
    _, sandbox = clients
    provenance = dict(report_body(1)["provenance"])
    del provenance["implementation_summary"]

    response = submit(sandbox, report_body(1, provenance=provenance), token=feedback_token)

    assert response.status_code == 422


REJECTED_REPORTS = [
    pytest.param({"idempotency_key": "short"}, id="key-too-short"),
    pytest.param({"idempotency_key": "has space key"}, id="key-with-space"),
    pytest.param({"idempotency_key": "-leading-dash"}, id="key-leading-dash"),
    pytest.param({"idempotency_key": "feedback-key-0001\n"}, id="key-trailing-newline"),
    pytest.param({"type": "bug"}, id="unknown-type"),
    pytest.param({"category": "misc"}, id="unknown-category"),
    pytest.param({"title": ""}, id="title-empty"),
    pytest.param({"title": "   "}, id="title-blank"),
    pytest.param({"title": "x" * 161}, id="title-161"),
    pytest.param({"observation": ""}, id="observation-empty"),
    pytest.param({"observation": "x" * 4001}, id="observation-4001"),
    pytest.param({"impact": None}, id="impact-null"),
    pytest.param({"expected_behavior": ""}, id="expected-empty-not-null"),
    pytest.param({"observed_at": "2026-12-16T10:00:00"}, id="observed-without-offset"),
    pytest.param({"observed_at": "yesterday"}, id="observed-not-a-time"),
]

REJECTED_PROVENANCE = [
    pytest.param({"uncommitted_changes": "true"}, id="flag-as-string"),
    pytest.param({"target_repository": "owner"}, id="repository-without-name"),
    pytest.param({"target_repository": "a/b/c"}, id="repository-with-three-parts"),
    pytest.param({"source_revision": "abc123"}, id="revision-six-characters"),
    pytest.param({"source_revision": "zzzzzzz"}, id="revision-not-hex"),
    pytest.param({"merge_commit": "abc"}, id="merge-commit-too-short"),
    pytest.param({"pull_request_url": "http://github.com/o/r/pull/1"}, id="pr-not-https"),
    pytest.param({"pull_request_url": "https://"}, id="pr-without-host"),
    pytest.param({"pull_request_url": "https://github.com/" + "a" * 290}, id="pr-over-300"),
    pytest.param({"branch": ""}, id="branch-empty"),
    pytest.param({"sandbox_id": "x" * 121}, id="sandbox-id-121"),
    pytest.param({"implementation_summary": "x" * 501}, id="summary-501"),
    pytest.param({"implementation_summary": None}, id="summary-null"),
]


@pytest.mark.parametrize("changes", REJECTED_REPORTS)
def test_an_invalid_report_is_422_and_persists_nothing(clients, feedback_token, tmp_path, changes):
    _, sandbox = clients

    response = submit(sandbox, report_body(1, **changes), token=feedback_token)

    assert response.status_code == 422, response.text
    assert count_rows(tmp_path, "agent_feedback_reports") == 0


@pytest.mark.parametrize("changes", REJECTED_PROVENANCE)
def test_an_invalid_provenance_is_422_and_persists_nothing(clients, feedback_token, tmp_path, changes):
    _, sandbox = clients

    response = submit(sandbox, provenance_body(report_body(1), **changes), token=feedback_token)

    assert response.status_code == 422, response.text
    assert count_rows(tmp_path, "agent_feedback_reports") == 0


def test_boundary_lengths_are_accepted(clients, feedback_token, tmp_path):
    _, sandbox = clients
    batch = [
        report_body(1, idempotency_key="abcdefgh"),
        report_body(2, idempotency_key="k" * 128),
        report_body(
            3,
            title="t" * 160,
            observation="o" * 4000,
            expected_behavior="e" * 2000,
            impact="i" * 2000,
            suspected_cause="s" * 2000,
            evidence="v" * 4000,
            recommendation="r" * 2000,
        ),
        provenance_body(
            report_body(4),
            implementation_summary="p" * 500,
            branch="b" * 200,
            source_revision="a" * 7,
            merge_commit="f" * 64,
            sandbox_id="x" * 120,
            pull_request_url=PR_URL_300,
            uncommitted_changes=False,
        ),
    ]

    response = submit(sandbox, *batch, token=feedback_token)

    assert response.status_code == 200, response.text
    assert [item["outcome"] for item in response.json()["accepted"]] == ["created"] * 4
    assert count_rows(tmp_path, "agent_feedback_reports") == 4


# Secret screen: refused text is a 422 that never echoes the secret.


@pytest.mark.parametrize("shape", sorted(SECRET_SHAPES))
def test_each_secret_shape_is_refused_in_an_observation(clients, feedback_token, tmp_path, shape):
    _, sandbox = clients
    secret = SECRET_SHAPES[shape]

    response = submit(sandbox, report_body(1, observation=f"The log showed {secret} in plain text."), token=feedback_token)

    assert response.status_code == 422
    assert secret not in response.text
    assert count_rows(tmp_path, "agent_feedback_reports") == 0


@pytest.mark.parametrize(
    "field", ["title", "expected_behavior", "impact", "suspected_cause", "evidence", "recommendation"]
)
def test_a_secret_is_refused_in_every_free_text_field(clients, feedback_token, field):
    _, sandbox = clients

    response = submit(sandbox, report_body(1, **{field: SECRET_SHAPES["github-token"]}), token=feedback_token)

    assert response.status_code == 422


@pytest.mark.parametrize("field", ["implementation_summary", "branch", "sandbox_id"])
def test_a_secret_is_refused_in_provenance_text(clients, feedback_token, field):
    _, sandbox = clients

    response = submit(
        sandbox, provenance_body(report_body(1), **{field: SECRET_SHAPES["github-token"]}), token=feedback_token
    )

    assert response.status_code == 422


def test_a_pull_request_url_carrying_a_password_is_refused(clients, feedback_token):
    _, sandbox = clients
    url = "https://" + "user:hunter2@" + "github.com/o/r/pull/1"

    response = submit(sandbox, provenance_body(report_body(1), pull_request_url=url), token=feedback_token)

    assert response.status_code == 422


def test_the_presented_sandbox_token_is_refused_when_quoted(clients, feedback_token):
    _, sandbox = clients

    response = submit(
        sandbox, report_body(1, observation=f"Saw the token {feedback_token} in a log."), token=feedback_token
    )

    assert response.status_code == 422
    assert feedback_token not in response.text


def test_the_bearer_secret_half_is_refused_when_quoted(clients, feedback_token):
    _, sandbox = clients
    secret = feedback_token.partition(".")[2]

    response = submit(sandbox, report_body(1, evidence=f"Leaked: {secret}"), token=feedback_token)

    assert response.status_code == 422
    assert secret not in response.text


def test_ordinary_words_that_name_secrets_are_accepted(clients, feedback_token):
    _, sandbox = clients
    observation = "The token budget ran out, the password reset page loaded, and a secret-santa banner showed."

    response = submit(sandbox, report_body(1, observation=observation), token=feedback_token)

    assert response.status_code == 200, response.text
