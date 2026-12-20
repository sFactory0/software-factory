"""Issue-page required checks, PR publication, and completion-comment receipts."""

from __future__ import annotations

import json

from sandbox.automations import AutomationStore
from sandbox.automations._models import Run

from issue_publication_support import (
    BASE,
    CANDIDATE,
    CheckContainer,
    CommentServer,
    artifact_for,
    executor_for,
    git_runner,
    issue_run,
    projection,
    setup,
    task,
)


def test_issue_page_publication_references_issue_and_posts_one_completion_comment(
    tmp_path,
):
    store, run, issue, server, github = setup(tmp_path)

    published = github.prepare_publication(
        run, artifact_for(tmp_path, run), BASE, "Implemented the fix", "[]"
    )

    assert published["state"] == "published"
    assert published["pr_url"] == "https://github.com/acme/widgets/pull/31"
    body = server.pulls[0]["body"]
    assert "Refs #9" in body and "Closes #9" not in body

    checks = [{"command": ["pytest", "-q"], "exit_code": 0}]
    comment = github.publish_completion_comment(
        run, "Implemented the fix", checks, pr_url=published["pr_url"]
    )

    assert comment["state"] == "commented"
    assert comment["comment_url"].endswith("#issuecomment-501")
    assert len(server.comments) == 1
    comment_body = server.comments[0]["body"]
    assert "Implemented the fix" in comment_body
    assert "pytest -q" in comment_body
    assert published["pr_url"] in comment_body
    assert "Closes #9" not in comment_body
    assert not [call for call in server.calls if call[0] == "PATCH"]
    assert server.issue["state"] == "open"

    again = github.publish_completion_comment(
        run, "Implemented the fix", checks, pr_url=published["pr_url"]
    )
    assert again["comment_url"] == comment["comment_url"]
    assert len(server.comments) == 1
    assert (
        store.get_comment_receipt(run.publication_id or run.id)["state"] == "commented"
    )


def test_inbox_issue_publication_keeps_the_existing_close_policy(tmp_path):
    _store, run, _issue, server, github = setup(tmp_path, authorized=False)

    published = github.prepare_publication(
        run, artifact_for(tmp_path, run), BASE, "Implemented the fix", "[]"
    )

    assert published["state"] == "published"
    body = server.pulls[0]["body"]
    assert "Closes #9" in body and "Refs #9" not in body


def test_ambiguous_pr_post_is_reconciled_to_one_pr(tmp_path):
    server = CommentServer(pr_post_status=503, pr_creates_on_error=True)
    store, run, _issue, _server, github = setup(tmp_path, server=server)

    published = github.prepare_publication(
        run, artifact_for(tmp_path, run), BASE, "Implemented the fix", "[]"
    )

    assert published["state"] == "published"
    assert len(server.pulls) == 1
    assert (
        len(
            [
                call
                for call in server.calls
                if call == ("POST", "/repos/acme/widgets/pulls")
            ]
        )
        == 1
    )
    receipt = store.get_receipt(run.id)
    assert receipt["state"] == "published" and receipt["pr_url"] == published["pr_url"]


def test_resume_after_ambiguous_push_reuses_one_branch_and_one_pr(tmp_path):
    """An interrupted push_intent must not move a resumed run onto a second branch."""
    server = CommentServer()
    store, original, issue, _server, _github = setup(tmp_path, server=server)
    pushes = []

    def interrupted_push(args, **_kwargs):
        if "push" in args:
            pushes.append(args[-1])
            if len(pushes) == 1:
                raise KeyboardInterrupt("simulated host stop after push intent")
        return git_runner(args, **_kwargs)

    github = server.github(store, git=interrupted_push)
    try:
        github.prepare_publication(
            original, artifact_for(tmp_path, original), BASE, "Implemented the fix", "[]"
        )
    except KeyboardInterrupt:
        pass
    else:  # pragma: no cover - the simulated stop must propagate
        raise AssertionError("the interrupted push did not stop publication")

    assert store.get_receipt(original.id)["state"] == "push_intent"
    store.update_run(original.id, status="needs_verification")
    resumed, existing, proposal = store.claim_issue_run(
        task(),
        issue,
        source="resume",
        resume_of=original.id,
        source_session_id=original.source_session_id,
        issue_authorized=True,
        verification_context=original.verification_context,
    )
    assert resumed is not None and existing is None and proposal is None

    published = github.prepare_publication(
        resumed, artifact_for(tmp_path, resumed), BASE, "Implemented the fix", "[]"
    )

    assert published["state"] == "published"
    assert len(pushes) == 2
    assert len(set(pushes)) == 1
    assert f"factory/automation-{original.id}" == pushes[0].removeprefix(
        "HEAD:refs/heads/"
    )
    assert len(server.pulls) == 1
    assert store.get_receipt(original.id)["state"] == "published"
    assert store.get_receipt(resumed.id) is None


def test_ambiguous_comment_post_is_reconciled_without_a_second_comment(tmp_path):
    server = CommentServer(comment_post_status=503, comment_creates_on_error=True)
    store, run, _issue, _server, github = setup(tmp_path, server=server)
    published = github.prepare_publication(
        run, artifact_for(tmp_path, run), BASE, "Implemented the fix", "[]"
    )

    first = github.publish_completion_comment(
        run, "Implemented the fix", [], pr_url=published["pr_url"]
    )
    second = github.publish_completion_comment(
        run, "Implemented the fix", [], pr_url=published["pr_url"]
    )
    refreshed = github.publish_completion_comment(
        run, "Implemented the fix", [], pr_url=published["pr_url"]
    )

    assert first["state"] == second["state"] == refreshed["state"] == "commented"
    assert len(server.comments) == 1
    assert (
        len(
            [
                call
                for call in server.calls
                if call == ("POST", "/repos/acme/widgets/issues/9/comments")
            ]
        )
        == 1
    )


def test_comment_failure_after_a_confirmed_pr_keeps_the_pr_link(tmp_path):
    server = CommentServer(comment_post_status=500)
    store, run, _issue, _server, github = setup(tmp_path, server=server)
    published = github.prepare_publication(
        run, artifact_for(tmp_path, run), BASE, "Implemented the fix", "[]"
    )

    failed = github.publish_completion_comment(
        run, "Implemented the fix", [], pr_url=published["pr_url"]
    )

    assert failed["state"] == "needs_verification"
    assert store.get_receipt(run.id)["pr_url"] == published["pr_url"]
    assert store.get_comment_receipt(run.id)["state"] == "needs_verification"


def test_resumed_run_inherits_the_publication_identity(tmp_path):
    store, original, issue, _server, _github = setup(tmp_path)
    store.update_run(
        original.id,
        status="partial",
        pr_url="https://github.com/acme/widgets/pull/31",
        verification=[{"command": ["pytest"], "exit_code": 0}],
    )

    resumed, existing, proposal = store.claim_issue_run(
        task(),
        issue,
        source="resume",
        resume_of=original.id,
        source_session_id=original.source_session_id,
        issue_authorized=True,
        verification_context=original.verification_context,
    )

    assert resumed is not None and existing is None and proposal is None
    assert resumed.publication_id == (original.publication_id or original.id)
    assert resumed.source_session_id == original.source_session_id
    assert resumed.issue_authorized is True
    assert isinstance(json.loads(resumed.model_dump_json()), dict)
    assert Run.model_validate_json(resumed.model_dump_json()).status == "queued"


def test_active_delegated_children_block_publication(tmp_path):
    store, run, _issue, server, github = setup(tmp_path)
    value = executor_for(tmp_path, store, server)
    value._remaining = lambda _run: 0
    children = [
        {
            "id": "child-1",
            "lineage": {
                "parentThreadId": "thread-1",
                "relationshipToParent": "subagent",
            },
            "status": "running",
        }
    ]
    value._load_meta = lambda *_args: {"thread_id": "thread-1"}

    result = value._complete(
        task(),
        run,
        1,
        CheckContainer(children=children),
        None,
        github,
        BASE,
        projection([["pass"]]),
        "t3-1",
    )

    assert result["status"] == "needs_verification"
    assert "still active" in store.get_run(run.id).error
    assert server.pulls == []


def test_partial_comment_failure_resumes_only_the_missing_comment(tmp_path):
    server = CommentServer(comment_post_status=500)
    store, run, _issue, _server, github = setup(tmp_path, server=server)
    value = executor_for(tmp_path, store, server)

    partial = value._complete(
        task(),
        run,
        1,
        CheckContainer(),
        None,
        github,
        BASE,
        projection([["pass"]]),
        "t3-1",
    )

    assert partial["status"] == "partial"
    persisted = store.get_run(run.id)
    assert persisted.pr_url == "https://github.com/acme/widgets/pull/31"
    assert persisted.comment_state == "needs_verification"
    assert persisted.failed_stage == "commenting"
    assert "Resume to post only the comment" in persisted.error
    assert len(server.pulls) == 1 and server.comments == []

    server.comment_post_status = 201
    resumed, _existing, _proposal = store.claim_issue_run(
        task(),
        run.issue,
        source="resume",
        resume_of=run.id,
        source_session_id=run.source_session_id,
        issue_authorized=True,
        verification_context=run.verification_context,
        publication_id=run.publication_id or run.id,
        allow_open_proposal=True,
    )
    from sandbox.automation_runtime._reconcile import reconcile_original

    completed = reconcile_original(value, resumed, 1)

    assert completed["status"] == "completed"
    assert store.get_run(run.id).status == "completed"
    assert store.get_run(run.id).comment_url.endswith("#issuecomment-501")
    assert store.get_run(resumed.id).comment_state == "commented"
    assert len(server.comments) == 1
    assert (
        len(
            [
                row
                for row in server.calls
                if row == ("POST", "/repos/acme/widgets/pulls")
            ]
        )
        == 1
    )

    # A crash after the comment receipt but before the original status write is
    # repaired by reconciliation, still without a second comment.
    store.update_run(run.id, status="partial")
    again = reconcile_original(value, resumed, 1)
    assert again is not None
    assert store.get_run(run.id).status == "completed"
    assert len(server.comments) == 1


def test_existing_comment_marker_is_reconciled_without_posting(tmp_path):
    store, run, _issue, server, github = setup(tmp_path)
    published = github.prepare_publication(
        run, artifact_for(tmp_path, run), BASE, "Implemented the fix", "[]"
    )
    marker = github._comment_marker("task", run.publication_id or run.id, run.issue)
    server.comments.append(
        {
            "id": 700,
            "body": f"{marker}\nAlready posted before the restart.",
            "html_url": ("https://github.com/acme/widgets/issues/9#issuecomment-700"),
        }
    )

    result = github.publish_completion_comment(
        run, "Implemented the fix", [], pr_url=published["pr_url"]
    )

    assert result["state"] == "commented"
    assert result["comment_url"].endswith("#issuecomment-700")
    assert len(server.comments) == 1
    assert (
        len(
            [
                call
                for call in server.calls
                if call == ("POST", "/repos/acme/widgets/issues/9/comments")
            ]
        )
        == 0
    )


def test_unintegrated_failed_delegated_work_blocks_publication(tmp_path):
    store, run, _issue, server, github = setup(tmp_path)
    value = executor_for(tmp_path, store, server)
    children = [
        {
            "id": "child-1",
            "lineage": {
                "parentThreadId": "thread-1",
                "relationshipToParent": "subagent",
            },
            "status": "failed",
        }
    ]
    value._load_meta = lambda *_args: {"thread_id": "thread-1"}

    result = value._complete(
        task(),
        run,
        1,
        CheckContainer(children=children),
        None,
        github,
        BASE,
        projection([["pass"]]),
        "t3-1",
    )

    assert result["status"] == "failed"
    assert "did not complete or integrate" in store.get_run(run.id).error
    assert server.pulls == []
