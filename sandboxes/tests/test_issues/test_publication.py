"""Publication races, ambiguous transport failures, and durable recovery."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
import pytest

from sandbox.issues._github import GitHubFailure
from sandbox.issues._models import DraftConflict, DraftFields, publication_body

pytestmark = pytest.mark.slow_sandbox


def test_concurrent_submit_makes_one_external_request(setup, improved):
    _, backend, github, *_ = setup
    entered, release = Event(), Event()
    receipt = github.create.return_value

    def slow_create(*_args):
        entered.set()
        assert release.wait(5)
        return receipt

    github.create.side_effect = slow_create
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(backend.publish, improved.id, improved.version)
        assert entered.wait(5)
        try:
            second = backend.publish(improved.id, improved.version)
            assert second.status == "publishing"
        finally:
            release.set()
        assert first.result().status == "published"
    github.create.assert_called_once()


def test_unknown_result_blocks_edits_discard_and_retry_until_recovered(setup, improved):
    store, backend, github, *_ = setup
    github.create.side_effect = httpx.ReadTimeout("response lost")
    unknown = backend.publish(improved.id, improved.version)
    assert unknown.status == "unknown"
    assert backend.publish(improved.id, improved.version).status == "unknown"
    assert backend.reconcile(improved.id).status == "unknown"
    fields = DraftFields.model_validate(improved.model_dump(include=set(DraftFields.model_fields)))
    with pytest.raises(DraftConflict):
        store.save_issue_draft(unknown.id, unknown.version, fields.model_dump())
    with pytest.raises(DraftConflict):
        store.discard_issue_draft(unknown.id, unknown.version)
    github.reconcile.return_value = {"number": 42, "html_url": "https://github.com/owner/app/issues/42"}
    assert backend.reconcile(improved.id).status == "published"
    github.create.assert_called_once()


def test_lost_receipt_write_recovers_without_second_create(setup, improved, monkeypatch):
    store, backend, github, *_ = setup
    original = store.finish_issue_publication
    monkeypatch.setattr(store, "finish_issue_publication", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("authority unavailable")))
    with pytest.raises(RuntimeError):
        backend.publish(improved.id, improved.version)
    monkeypatch.setattr(store, "finish_issue_publication", original)
    assert backend.publish(improved.id, improved.version).status == "publishing"
    github.reconcile.return_value = github.create.return_value
    assert backend.reconcile(improved.id).issue_number == 42
    github.create.assert_called_once()


@pytest.mark.parametrize("status,expected", [(403, "draft"), (422, "draft"), (429, "draft"), (500, "unknown"), (502, "unknown")])
def test_definitive_rejection_versus_ambiguous_server_failure(setup, improved, status, expected):
    _, backend, github, *_ = setup
    github.create.side_effect = GitHubFailure(status, "GitHub rejection")
    result = backend.publish(improved.id, improved.version)
    assert result.status == expected
    assert result.body == improved.body


def test_failed_reservation_commit_never_calls_github_create(setup, improved, monkeypatch):
    store, backend, github, *_ = setup
    monkeypatch.setattr(store, "_before_commit", lambda: (_ for _ in ()).throw(RuntimeError("commit failed")))
    with pytest.raises(RuntimeError):
        backend.publish(improved.id, improved.version)
    github.create.assert_not_called()
    assert store.get_issue_draft(improved.id).status == "draft"


def test_publication_keeps_unknowns_and_stable_recovery_marker(improved):
    body = publication_body(improved)
    assert "Unknown / not confirmed: What error appears?" in body
    assert body.endswith(f"<!-- software-factory-issue-draft:{improved.id} -->")
