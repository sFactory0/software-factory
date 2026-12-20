"""Honest Resume/Restart verification and survival metadata for Automation Runs."""
from __future__ import annotations

import hashlib
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from automation_recovery_support import (
    catalog,
    run_with_workspace,
    task as make_task,
)
from sandbox.automations import AutomationService, AutomationStore
from sandbox.automations._models import IssueSnapshot, Run
from sandbox.automations._recovery import inspection_updates, inspect_host_recovery
from sandbox.automations._routes import create_router


def test_stored_records_without_survival_fields_load_with_honest_defaults():
    run = Run.model_validate_json(
        '{"id":"' + "1" * 32 + '","task_id":"t","task_revision":1,"source":"manual","status":"interrupted"}'
    )
    assert run.checkout_survived is None
    assert run.conversation_survived is None
    assert run.execution_location == "host"
    assert run.restart_of is None


def test_survival_flags_and_artifact_reference_persist_across_store_reopen(tmp_path):
    store = AutomationStore(tmp_path / "factory.db")
    task = store.create_task(make_task())
    run = store.create_run(task, "manual")
    base = run_with_workspace(tmp_path, run.id)
    directory = tmp_path / "automations" / "runs" / run.id
    (directory / "artifacts").mkdir(exist_ok=True)
    (directory / "artifacts" / "result.bundle").write_bytes(b"bundle")
    (directory / "artifacts" / "bundle.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "run_id": run.id,
                "publication_id": run.id,
                "base_commit": base,
                "head_commit": "b" * 40,
                "bundle": "result.bundle",
            }
        )
    )
    inspection = inspect_host_recovery(
        tmp_path,
        run.model_copy(update={"thread_id": "thread-1", "base_commit": base}),
    )
    assert inspection.resumable is True
    store.update_run(
        run.id,
        status="interrupted",
        thread_id="thread-1",
        base_commit=base,
        **inspection_updates(inspection),
    )

    reopened = AutomationStore(tmp_path / "factory.db").get_run(run.id)
    assert reopened.checkout_survived is True
    assert reopened.conversation_survived is True
    assert reopened.artifact_path == str(directory / "artifacts" / "result.bundle")
    assert reopened.artifact_head == "b" * 40


def test_resume_verifies_checkout_and_thread_then_continues_same_publication(tmp_path):
    store = AutomationStore(tmp_path / "factory.db")
    service = AutomationService(
        store, repo_catalog=catalog(), allowed_org="acme", sign_in_ready=lambda *_: True
    )
    task = store.create_task(make_task())
    original = store.create_run(task, "manual")
    base = run_with_workspace(tmp_path, original.id)
    store.update_run(
        original.id,
        status="failed",
        thread_id="thread-1",
        base_commit=base,
    )

    resumed = service.resume(original.id)

    assert resumed.source == "resume"
    assert resumed.resume_of == original.id and resumed.restart_of is None
    assert resumed.publication_id == original.publication_id
    assert resumed.base_commit == base
    assert resumed.checkout_survived is True
    assert resumed.conversation_survived is True


def test_resume_refuses_missing_workspace_reports_lost_and_persists_flags(tmp_path):
    store = AutomationStore(tmp_path / "factory.db")
    calls = []

    class RecordingGitHub:
        def issue_snapshot(self, *args, **kwargs):
            calls.append("issue_snapshot")
            raise AssertionError("Resume must verify host artifacts before GitHub")

        def open_pr_guard(self, *args, **kwargs):
            calls.append("open_pr_guard")
            raise AssertionError("Resume must verify host artifacts before GitHub")

    service = AutomationService(
        store,
        repo_catalog=catalog(),
        allowed_org="acme",
        sign_in_ready=lambda *_: True,
        github=RecordingGitHub(),
    )
    task = store.create_task(make_task())
    issue = IssueSnapshot(
        repo="acme/widgets", number=9, title="Issue", body="Body",
        url="https://github.com/acme/widgets/issues/9",
        updated_at="2026-12-07T00:00:00Z", fingerprint="fingerprint",
    )
    original, _, _ = store.claim_issue_run(
        task, issue, source_session_id="s" * 32, issue_authorized=True
    )
    base = run_with_workspace(tmp_path, original.id, checkout=False, thread=False)
    store.update_run(
        original.id,
        status="interrupted",
        thread_id="thread-1",
        base_commit=base,
    )

    with pytest.raises(ValueError, match="Resume is unavailable") as failure:
        service.resume(original.id)

    assert "Restart" in str(failure.value)
    assert calls == []
    saved = store.get_run(original.id)
    assert saved.status == "interrupted"
    assert saved.checkout_survived is False
    assert saved.conversation_survived is False
    assert saved.abandoned_at
    assert "Automation checkout is unavailable" in (saved.error or "")
    assert len(store.list_runs()) == 1


@pytest.mark.parametrize(
    ("location_fields", "problem", "expected"),
    [
        (
            {"execution_location": "sandbox", "sandbox_id": "sb-1", "sandbox_name": "Box", "sandbox_profile": "work"},
            "Sandbox profile no longer matches",
            "Sandbox profile no longer matches",
        ),
        (
            {"execution_location": "sandbox", "sandbox_id": "sb-1", "sandbox_name": "Box", "sandbox_profile": "work"},
            None,
            None,
        ),
        ({"execution_location": "sandbox"}, None, "Saved sandbox identity/profile is incomplete"),
    ],
)
def test_resume_verifies_sandbox_identity_and_profile_through_future_seam(
    tmp_path, location_fields, problem, expected
):
    store = AutomationStore(tmp_path / "factory.db")
    task = store.create_task(make_task())
    original = store.create_run(task, "manual", base_commit=None)
    base = run_with_workspace(tmp_path, original.id)
    store.update_run(
        original.id,
        status="interrupted",
        thread_id="thread-1",
        base_commit=base,
        **location_fields,
    )
    service = AutomationService(
        store,
        repo_catalog=catalog(),
        allowed_org="acme",
        sign_in_ready=lambda *_: True,
        sandbox_verifier=lambda _run: problem,
    )

    if expected is None:
        resumed = service.resume(original.id)
        assert resumed.execution_location == "sandbox"
        assert resumed.sandbox_id == "sb-1" and resumed.sandbox_profile == "work"
    else:
        with pytest.raises(ValueError, match=expected) as failure:
            service.resume(original.id)
        assert "Restart" in str(failure.value)
        saved = store.get_run(original.id)
        assert saved.status == "interrupted"
        assert saved.checkout_survived is True
        assert saved.error and expected in saved.error


def test_restart_preserves_publication_identity_receipts_and_rebuilds_from_bundle(tmp_path):
    store = AutomationStore(tmp_path / "factory.db")
    service = AutomationService(
        store, repo_catalog=catalog(), allowed_org="acme", sign_in_ready=lambda *_: True
    )
    task = store.create_task(make_task())
    original = store.create_run(task, "manual")
    base = run_with_workspace(tmp_path, original.id, checkout=False, thread=False)
    directory = tmp_path / "automations" / "runs" / original.id
    (directory / "artifacts").mkdir(parents=True)
    (directory / "artifacts" / "result.bundle").write_bytes(b"bundle")
    (directory / "artifacts" / "bundle.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "run_id": original.id,
                "publication_id": original.publication_id,
                "base_commit": base,
                "head_commit": "b" * 40,
                "bundle": "result.bundle",
                "size_bytes": 6,
                "sha256": hashlib.sha256(b"bundle").hexdigest(),
            }
        )
    )
    store.receipt(
        original.publication_id or original.id,
        "published",
        pr_url="https://github.com/acme/widgets/pull/4",
    )
    store.comment_receipt(original.publication_id or original.id, "needs_verification")
    store.update_run(
        original.id,
        status="partial",
        base_commit=base,
        pr_url="https://github.com/acme/widgets/pull/4",
    )

    restarted = service.restart(original.id)

    assert restarted.id != original.id
    assert restarted.source == "restart"
    assert restarted.restart_of == original.id and restarted.resume_of is None
    assert restarted.publication_id == original.publication_id
    assert restarted.base_commit == base
    assert restarted.artifact_path == str(directory / "artifacts" / "result.bundle")
    assert restarted.artifact_head == "b" * 40
    assert store.get_receipt(original.publication_id or original.id)["state"] == "published"


def test_restart_route_queues_explicit_restart_without_provider_calls(tmp_path):
    store = AutomationStore(tmp_path / "factory.db")
    service = AutomationService(
        store, repo_catalog=catalog(), allowed_org="acme", sign_in_ready=lambda *_: True
    )
    task = store.create_task(make_task())
    original = store.create_run(task, "manual")
    base = run_with_workspace(tmp_path, original.id, checkout=False, thread=False)
    store.update_run(original.id, status="interrupted", base_commit=base)
    app = FastAPI()
    app.include_router(
        create_router(lambda: service, management_permission=lambda _request: True)
    )
    client = TestClient(app)

    response = client.post(f"/api/automation-runs/{original.id}/restart")

    assert response.status_code == 200, response.text
    restarted = response.json()
    assert restarted["id"] != original.id
    assert restarted["source"] == "restart"
    assert restarted["restart_of"] == original.id
    assert restarted["publication_id"] == original.publication_id
    assert restarted["base_commit"] == base
    assert restarted["status"] == "queued"
    assert len(store.list_runs()) == 2
