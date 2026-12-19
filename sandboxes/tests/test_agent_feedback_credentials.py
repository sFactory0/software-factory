"""Feedback-only sandbox credentials (contract section 1): issuance, verification, route rules and the path gate."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sandbox.factory_db import FactoryDatabase
from sandbox.sandbox_credentials._models import SandboxCredentialScope
from sandbox.sandbox_credentials._store import SandboxCredentialStore
from test_agent_feedback_support import clients, feedback_github  # noqa: F401 - shared test fixtures

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def store(tmp_path) -> SandboxCredentialStore:
    return SandboxCredentialStore(FactoryDatabase(tmp_path / "factory.db"))


def _issue(operator: TestClient, body: dict) -> dict:
    response = operator.post("/api/sandbox-credentials", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# Store-level rules: what may be stored, and how a stored row reads back.


@pytest.mark.parametrize("repository", [None, "", "   "])
def test_feedback_only_credential_verifies_with_an_empty_repository(store, repository):
    credential_id, secret = store.issue(repository, ("agent-feedback",))

    scope = store.verify(f"{credential_id}.{secret}")

    assert scope is not None
    assert scope.repository == ""
    assert scope.actions == frozenset({"agent-feedback"})
    assert scope.allows("agent-feedback")
    assert not scope.allows("project-records")


def test_feedback_only_credential_stores_the_empty_string_as_its_repository(tmp_path):
    database = FactoryDatabase(tmp_path / "factory.db")
    SandboxCredentialStore(database).issue(None, ("agent-feedback",))

    with database.read() as conn:
        stored = conn.execute("SELECT repository FROM sandbox_credentials").fetchone()[0]

    assert stored == ""


@pytest.mark.parametrize("repository", [None, "", "  "])
def test_project_records_without_a_repository_is_refused(store, repository):
    with pytest.raises(ValueError):
        store.issue(repository)
    with pytest.raises(ValueError):
        store.issue(repository, ("project-records", "agent-feedback"))


@pytest.mark.parametrize("repository", ["software-factory", "owner/name/extra", "/name"])
def test_a_malformed_repository_is_refused_even_for_feedback(store, repository):
    with pytest.raises(ValueError):
        store.issue(repository, ("agent-feedback",))


def test_feedback_credential_may_name_a_repository_and_stays_feedback_only(store):
    credential_id, secret = store.issue("Example-Org/My-App", ("agent-feedback",))

    scope = store.verify(f"{credential_id}.{secret}")

    assert scope is not None
    assert scope.repository == "example-org/my-app"
    assert not scope.allows("project-records")


def test_revoked_feedback_only_credential_no_longer_verifies(store):
    credential_id, secret = store.issue(None, ("agent-feedback",))

    assert store.revoke(credential_id)

    assert store.verify(f"{credential_id}.{secret}") is None


def test_an_empty_repository_scope_never_allows_project_records():
    scope = SandboxCredentialScope("cred-1", "", frozenset({"project-records", "agent-feedback"}))

    assert not scope.allows("project-records")
    assert scope.allows("agent-feedback")
    assert scope.repository_name == ""


# Route rules: the Dashboard issues the credential and names its scope.


def test_operator_issues_a_feedback_only_credential_with_a_null_repository(clients):
    operator, _ = clients

    issued = _issue(operator, {"repository": None, "actions": ["agent-feedback"]})

    assert issued["repository"] is None
    assert issued["actions"] == ["agent-feedback"]
    assert issued["credential"].startswith(f"{issued['id']}.")


def test_operator_issues_a_feedback_only_credential_without_a_repository_key(clients):
    operator, _ = clients

    issued = _issue(operator, {"actions": ["agent-feedback"]})

    assert issued["actions"] == ["agent-feedback"]


@pytest.mark.parametrize(
    "body",
    [
        {"repository": None},
        {"repository": ""},
        {"repository": None, "actions": ["project-records"]},
        {"repository": "", "actions": ["project-records"]},
        {"repository": None, "actions": ["project-records", "agent-feedback"]},
        {"actions": ["project-records"]},
    ],
)
def test_project_records_without_a_repository_is_422(clients, body):
    operator, _ = clients

    response = operator.post("/api/sandbox-credentials", json=body)

    assert response.status_code == 422, response.text


def test_a_malformed_repository_is_still_400(clients):
    operator, _ = clients

    response = operator.post(
        "/api/sandbox-credentials", json={"repository": "not-qualified", "actions": ["agent-feedback"]}
    )

    assert response.status_code == 400


def test_repository_scoped_credential_issuance_is_unchanged(clients):
    operator, _ = clients

    issued = _issue(operator, {"repository": "example-org/my-app"})

    assert issued["repository"] == "example-org/my-app"
    assert issued["actions"] == ["project-records"]


# Path gate and action checks: what a feedback-only credential can reach.


def test_feedback_only_credential_reaches_no_project_records_or_dashboard_route(clients):
    operator, sandbox = clients
    token = _issue(operator, {"repository": None, "actions": ["agent-feedback"]})["credential"]

    assert sandbox.get("/api/project-records/tree", headers=_bearer(token)).status_code == 403
    assert sandbox.get(
        "/api/project-records", params={"directory": "projects"}, headers=_bearer(token)
    ).status_code == 403
    assert sandbox.get("/api/decisions", headers=_bearer(token)).status_code == 403
    assert sandbox.get("/api/sandbox-credentials", headers=_bearer(token)).status_code == 403


def test_the_removed_inbox_routes_no_longer_exist(clients):
    operator, sandbox = clients
    token = _issue(operator, {"repository": None, "actions": ["agent-feedback"]})["credential"]

    assert sandbox.get("/api/agent-feedback/reports", headers=_bearer(token)).status_code == 404
    assert sandbox.delete(
        "/api/agent-feedback/reports/afr-000000000000", headers=_bearer(token)
    ).status_code == 404


def test_repository_credential_without_the_feedback_action_is_403_on_submissions(clients):
    operator, sandbox = clients
    token = _issue(operator, {"repository": "example-org/my-app"})["credential"]

    response = sandbox.post("/api/agent-feedback/submissions", json={"reports": []}, headers=_bearer(token))

    assert response.status_code == 403


def test_the_action_refusal_comes_before_body_validation(clients):
    operator, sandbox = clients
    token = _issue(operator, {"repository": "example-org/my-app"})["credential"]

    response = sandbox.post(
        "/api/agent-feedback/submissions", json={"reports": [{"unexpected": True}]}, headers=_bearer(token)
    )

    assert response.status_code == 403


def test_a_repository_credential_with_both_actions_keeps_project_records(clients):
    operator, sandbox = clients
    token = _issue(
        operator, {"repository": "example-org/my-app", "actions": ["project-records", "agent-feedback"]}
    )["credential"]

    assert sandbox.get("/api/project-records/tree", headers=_bearer(token)).status_code == 200
    assert sandbox.post("/api/agent-feedback/submissions", json={"reports": []}, headers=_bearer(token)).status_code == 200


def test_a_revoked_feedback_credential_is_401_on_submissions(clients):
    operator, sandbox = clients
    issued = _issue(operator, {"repository": None, "actions": ["agent-feedback"]})
    revoked = operator.delete(f"/api/sandbox-credentials/{issued['id']}")

    response = sandbox.post(
        "/api/agent-feedback/submissions", json={"reports": []}, headers=_bearer(issued["credential"])
    )

    assert revoked.status_code == 204
    assert response.status_code == 401
