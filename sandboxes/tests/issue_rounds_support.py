"""Shared route fixtures for Issue verification round and operator-question tests."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sandbox.apps._github_repos import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.automations import AutomationStore
from sandbox.automations._github import AutomationGitHub
from sandbox.issue_workspace import (
    IssueWorkspaceService,
    VerificationEvidence,
    VerificationQuestion,
    VerificationResult,
    VerificationRound,
    create_router,
)
from sandbox.issue_workspace._store import IssueWorkspaceStore

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
CATALOG = RepositoryCatalogCache(
    org="acme",
    repos=[
        CachedGitHubRepo(
            full_name="acme/widgets",
            name="widgets",
            owner="acme",
            default_branch="main",
        )
    ],
)
MODELS = [
    {
        "provider": "codex",
        "model": "gpt-verification",
        "option_key": "reasoningEffort",
        "options": ["low", "high"],
        "default_option": "low",
    },
    {
        "provider": "claude",
        "model": "claude-verification",
        "option_key": "effort",
        "options": ["low", "high"],
        "default_option": "high",
    },
]
MODEL = {
    "provider": "codex",
    "sign_in_id": "sign-in-1",
    "model": "gpt-verification",
    "options": {"reasoningEffort": "high"},
}
OTHER_MODEL = {
    "provider": "claude",
    "sign_in_id": "sign-in-2",
    "model": "claude-verification",
    "options": {"effort": "low"},
}
QUESTIONS = [
    ("Should the old endpoint be removed?", "Yes, remove it in the update"),
    ("Keep the compatibility shim?", "Yes, keep it until the next major release"),
]


def issue_row(number=9):
    return {
        "number": number,
        "title": "Verify this Issue",
        "state": "open",
        "body": "Full Markdown body",
        "html_url": f"https://github.com/acme/widgets/issues/{number}",
        "updated_at": "2026-12-07T00:00:00Z",
        "labels": [{"name": "bug"}],
    }


def handler_for():
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request):
        calls.append((request.method, request.url.path))
        if request.url.path == "/repos/acme/widgets/issues/9":
            return httpx.Response(200, json=issue_row())
        if request.url.path.endswith("/dependencies/blocked_by"):
            return httpx.Response(200, json=[])
        if request.url.path.endswith("/dependencies/blocking"):
            return httpx.Response(200, json=[])
        return httpx.Response(404, json={"message": "not found"})

    return handler, calls


def service_for(tmp_path, handler, *, baseline_factory=None):
    automations = AutomationStore(tmp_path / "factory.db")
    store = IssueWorkspaceStore(
        tmp_path / "factory.db", automations=automations, clock=lambda: NOW.timestamp()
    )
    github = AutomationGitHub(
        SimpleNamespace(),
        automations,
        token_resolver=lambda: "synthetic-token",
        http_transport=httpx.MockTransport(handler),
    )
    service = IssueWorkspaceService(
        CATALOG,
        "acme",
        github,
        store=store,
        model_catalog=lambda: MODELS,
        sign_in_ready=lambda provider, sign_in: sign_in in {"sign-in-1", "sign-in-2"},
        baseline_factory=baseline_factory,
    )
    return service, store


def client_for(service):
    app = FastAPI()
    app.include_router(
        create_router(lambda: service, management_permission=lambda _r: True)
    )
    return TestClient(app)


def start(client, model=None):
    return client.post(
        "/api/issue-workspace/sessions",
        json={"repo": "widgets", "number": 9, "model": model or MODEL},
    )


def findings_for(round_index: int, questions=None):
    return VerificationResult(
        recommendation="valid",
        summary=f"Findings for round {round_index}",
        evidence=[VerificationEvidence(file=f"src/round{round_index}.py", lines="1-5")],
        questions=[
            VerificationQuestion(
                id=f"r{round_index}-{index}",
                round=round_index,
                text=text,
                recommended_answer=recommended,
            )
            for index, (text, recommended) in enumerate(questions or [], start=1)
        ],
    )


def awaiting(client, store, questions=None):
    session = start(client).json()
    findings = findings_for(1, questions)
    round_one = VerificationRound(
        index=1,
        state="awaiting",
        questions=findings.questions,
        findings=findings.model_copy(update={"questions": []}),
        created_at="2026-12-07T12:00:00Z",
    )
    store.update_session(
        session["id"],
        state="awaiting_answers",
        findings=findings,
        rounds=[round_one],
        remaining_seconds=600,
        deadline_at=None,
        thread_id="t" * 32,
        container_id="factory-automation-" + session["id"],
        workspace_path=f"/workspace/{session['id']}",
    )
    return session, round_one


def answer(client, session_id, round_index, rows):
    return client.post(
        f"/api/issue-workspace/sessions/{session_id}/answers",
        json={"round": round_index, "answers": rows},
    )
