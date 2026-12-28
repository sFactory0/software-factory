"""Authenticated workflow, ownership, templates, and optimistic edits."""

import json

from fastapi.testclient import TestClient
import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.issues._models import DraftConflict, DraftFields
from sandbox.writing_model import WritingModelUnavailable
from sandbox.web import app

pytestmark = pytest.mark.slow_sandbox


def test_authentication_and_cached_list(setup):
    _, _, github, _, client = setup
    with TestClient(app) as anonymous:
        for path in ("", "/id", "/id/improve", "/id/publish", "/id/reconcile", "/id/save", "/id/discard"):
            response = anonymous.get("/api/scratchpad/issues" + path) if path in {"", "/id"} else anonymous.post("/api/scratchpad/issues" + path, json={"version": 1})
            assert response.status_code == 401
    response = client.get("/api/scratchpad/issues")
    assert response.json() == []
    assert response.headers["cache-control"] == "no-store"
    github.validate.assert_not_called()


def test_end_to_end_review_questions_publication_and_durable_receipt(setup):
    store, _, github, refine, client = setup
    base = "/api/scratchpad/issues"
    raw = client.post(base, json={"repo": "owner/app", "raw_text": "Login fails"})
    assert raw.status_code == 201
    draft = raw.json()
    path = base + "/" + draft["id"]
    response = client.post(path + "/publish", json={"version": draft["version"]})
    assert response.status_code == 400
    assert "Improve and review" in response.json()["detail"]
    github.issue_type.assert_not_called()
    github.create.assert_not_called()
    draft = client.post(path + "/improve", json={"version": draft["version"]}).json()
    assert draft["kind"] == "bug"
    assert draft["questions"] == ["What error appears?"]
    assert "Login fails" in refine.call_args.args[0]
    assert client.post(path + "/publish", json={"version": draft["version"]}).status_code == 400
    fields = DraftFields.model_validate({k: draft[k] for k in DraftFields.model_fields}).model_dump()
    fields.update(title="My reviewed title", body="## Actual behavior\nReviewed body", acknowledge_unknowns=True)
    draft = client.post(path + "/save", json={"version": draft["version"], "fields": fields}).json()
    result = client.post(path + "/publish", json={"version": draft["version"]}).json()
    assert result["status"] == "published"
    assert result["issue_url"].endswith("/42")
    github.issue_type.assert_called_once_with("bug")
    assert github.create.call_args.args[0].title == "My reviewed title"
    assert client.get(base).json() == []
    assert client.post(path + "/publish", json={"version": 1}).json()["issue_number"] == 42
    github.create.assert_called_once()
    restarted = FactoryStateStore(root_dir=store.root_dir)
    assert restarted.get_issue_draft(draft["id"]).issue_number == 42


def test_stale_edits_rejected_and_retarget_requires_improvement(setup, improved):
    store, backend, *_ = setup
    fields = DraftFields.model_validate(improved.model_dump(include=set(DraftFields.model_fields)))
    saved = backend.save(improved.id, improved.version, fields.model_copy(update={"title": "New title"}).model_dump())
    with pytest.raises(DraftConflict):
        backend.save(improved.id, improved.version, fields.model_dump())
    with pytest.raises(DraftConflict):
        backend.publish(improved.id, improved.version)
    moved = backend.save(saved.id, saved.version, fields.model_copy(update={"repo": "owner/other"}).model_dump())
    assert moved.body == fields.body
    assert not moved.improved and not moved.questions and not moved.acknowledge_unknowns
    with pytest.raises(ValueError, match="Improve"):
        store.claim_issue_publication(moved.id, moved.version)


def test_ai_response_cannot_overwrite_newer_edits(setup):
    store, backend, _, refine, _ = setup
    draft = backend.create({"repo": "owner/app", "raw_text": "A bug"})
    result = refine.return_value

    def edit_during_inference(_prompt):
        fields = DraftFields.model_validate(draft.model_dump(include=set(DraftFields.model_fields)))
        store.save_issue_draft(draft.id, draft.version, fields.model_copy(update={"body": "Concurrent edit"}).model_dump())
        return result

    refine.side_effect = edit_during_inference
    with pytest.raises(DraftConflict):
        backend.improve(draft.id, draft.version)
    assert store.get_issue_draft(draft.id).body == "Concurrent edit"


def test_scope_and_untrusted_state_fields(setup):
    _, backend, github, _, client = setup
    for repo in ("someone/app", "owner/not-in-catalog", "owner/config", "owner/../other"):
        with pytest.raises(ValueError):
            backend.create({"repo": repo})
    assert client.post("/api/scratchpad/issues", json={"repo": "owner/app", "improved": True}).status_code == 422
    github.create.assert_not_called()


def test_ai_failure_preserves_complete_draft_and_answers(setup):
    store, backend, _, refine, _ = setup
    draft = backend.create({"repo": "owner/app", "raw_text": "Exact original", "answers": "Exact answers"})
    refine.side_effect = RuntimeError("model unavailable")
    with pytest.raises(RuntimeError):
        backend.improve(draft.id, draft.version)
    assert store.get_issue_draft(draft.id) == draft
    assert json.loads(refine.call_args.args[0].split("Input:\n", 1)[1])["draft"]["answers"] == "Exact answers"


def test_model_quota_failure_is_visible_and_keeps_saved_content(setup):
    store, backend, _, refine, client = setup
    draft = backend.create({"repo": "owner/app", "raw_text": "My bug report"})
    refine.side_effect = WritingModelUnavailable("The Writing Model has reached its free usage limit. Your draft is saved.")
    response = client.post(f"/api/scratchpad/issues/{draft.id}/improve", json={"version": draft.version})
    assert response.status_code == 502
    assert "free usage limit" in response.json()["detail"]
    assert store.get_issue_draft(draft.id) == draft
