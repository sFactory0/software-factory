"""Independent checks and idempotent PR/comment publication for one Automation Run."""

from __future__ import annotations

import json

from sandbox.automations._bundle import BundleError
from sandbox.automations._models import issue_page_run, now_iso

from ._orchestration import _status, subagent_threads
from ._sink import RunSink
from ._state import verification_tail


def _delegation_blocker(sink: RunSink, container, run, fence):
    """Refuse publication while a delegated child is active or not integrated."""
    thread_id = getattr(run, "thread_id", None)
    if not thread_id:
        try:
            thread_id = sink.load_meta(container).get("thread_id")
        except Exception:
            thread_id = None
    if not thread_id:
        return None
    try:
        children = subagent_threads(container, thread_id)
    except Exception:
        return (
            "needs_verification",
            "Delegated subagent state could not be read; no pull request was created",
        )
    waits = 0
    while any(_status(row) in {"running", "queued"} for row in children):
        waits += 1
        if sink.remaining(run) <= 1 or waits > 30:
            return (
                "needs_verification",
                "Delegated subagents are still active; no pull request was created",
            )
        sink.sleep(min(2, max(0.05, sink.remaining(run))))
        sink.ensure_active(run, fence)
        try:
            children = subagent_threads(container, thread_id)
        except Exception:
            return (
                "needs_verification",
                "Delegated subagent state could not be read; no pull request was created",
            )
    if any(_status(row) == "blocked" for row in children):
        return (
            "failed",
            "Delegated subagent work did not complete or integrate; no pull request was created",
        )
    return None


def finalize_completion_comment(
    sink: RunSink,
    run,
    fence,
    original,
    receipt,
    *,
    summary=None,
    verification=None,
    github=None,
):
    """Post or reconcile the one completion comment for a confirmed PR."""
    pr_url = receipt.get("pr_url") or getattr(original, "pr_url", None)
    summary = (
        summary if summary is not None else getattr(original, "summary", None)
    ) or "Automated implementation published."
    verification = (
        verification
        if verification is not None
        else getattr(original, "verification", None)
    ) or []
    github = github or sink.publisher()
    try:
        result = github.publish_completion_comment(
            original, summary, verification, pr_url=pr_url
        )
    except Exception:
        result = {"state": "needs_verification", "error": "comment request failed"}
    if result.get("state") == "commented":
        comment_url = result.get("comment_url")
        if original.id != run.id:
            sink.store.update_run(
                original.id,
                status="completed",
                pr_url=pr_url,
                summary=summary,
                verification=verification,
                comment_url=comment_url,
                comment_state="commented",
                error=None,
                failed_stage=None,
                finished_at=now_iso(),
            )
        return sink.finish(
            run,
            fence,
            "completed",
            summary=summary,
            pr_url=pr_url,
            verification=verification,
            comment_url=comment_url,
            comment_state="commented",
        )
    detail = result.get("error") or "the completion comment was not confirmed"
    error = (
        f"The pull request was published at {pr_url}, but the Issue completion "
        f"comment was not confirmed. Resume to post only the comment: {detail}"
    )
    target = original if original.id != run.id else None
    if target is not None:
        sink.store.update_run(
            target.id,
            status="partial",
            pr_url=pr_url,
            summary=summary,
            verification=verification,
            comment_state="needs_verification",
            error=error,
            failed_stage="commenting",
            finished_at=now_iso(),
        )
    return sink.finish(
        run,
        fence,
        "partial",
        summary=summary,
        pr_url=pr_url,
        verification=verification,
        comment_state="needs_verification",
        error=error,
        failed_stage="commenting",
    )


def _required_checks(task, run, final):
    """Return the effective checks and whether they came from repository settings.

    A declared required check is repository-owned on every path, so a Saved task
    inherits the shared configuration and an agent's own command list cannot
    bypass it. An Issue-page run with no declaration is blocked; a Saved task
    with no declaration keeps the agent-reported verification commands.
    """
    declared = [list(argv) for argv in getattr(task, "required_checks", []) or []]
    if declared:
        return declared, True
    if issue_page_run(run):
        return [], True
    commands = final.get("verification_commands") or []
    return commands, False


def verify_and_publish(sink: RunSink, task, run, fence, container, github, base, final):
    """Run required checks before the trusted publisher may create a PR."""
    summary = str(final.get("summary", ""))[:1000]
    commands, repository_owned = _required_checks(task, run, final)
    sink.persist(run, fence, status="checking", verification=[], failed_stage=None)
    if repository_owned and not commands:
        return sink.finish(
            run,
            fence,
            "failed",
            summary=summary,
            error=(
                "Repository automation settings declare no required checks; add at "
                "least one required check in Repository settings before implementing "
                "an Issue. No pull request was created"
            ),
            verification=[],
            failed_stage="checking",
        )
    verification = []
    for argv in commands:
        sink.ensure_active(run, fence)
        result = container.stage(
            task.image_digest,
            argv,
            timeout=sink.remaining(run),
            check_cancel=lambda: sink.ensure_active(run, fence),
        )
        row = {"command": argv, "exit_code": result.returncode}
        if repository_owned:
            row["source"] = "repository"
        verification.append(row)
        sink.persist(run, fence, verification=verification)
        sink.log(
            run,
            fence,
            f"Verification {' '.join(argv)} exited {result.returncode}",
        )
        if result.returncode:
            tail = verification_tail(result)
            if tail:
                sink.log(run, fence, f"Verification output tail: {tail}")
            return sink.finish(
                run,
                fence,
                "failed",
                summary=summary,
                error=(
                    f"Required check failed: {' '.join(argv)} exited "
                    f"{result.returncode}; no pull request was created"
                ),
                verification=verification,
                failed_stage="checking",
            )
    blocker = _delegation_blocker(sink, container, run, fence)
    if blocker is not None:
        return sink.finish(
            run,
            fence,
            blocker[0],
            summary=summary,
            error=blocker[1],
            verification=verification,
            failed_stage="checking",
        )
    try:
        bundle = sink.bundle(container, task.image_digest, run, fence, base)
    except BundleError as exc:
        return sink.finish(
            run,
            fence,
            "failed",
            summary=summary,
            error=str(exc),
            verification=verification,
            failed_stage="publishing",
        )
    if not bundle:
        return sink.finish(
            run,
            fence,
            "no_change",
            summary=summary or "Verification passed with no changes",
            verification=verification,
        )
    sink.persist(run, fence, status="publishing", verification=verification)
    sink.ensure_active(run, fence)
    receipt = github.prepare_publication(
        run,
        bundle,
        base,
        summary or f"Automation: {task.name}",
        json.dumps(verification, separators=(",", ":")),
        guard=lambda: sink.ensure_active(run, fence),
    )
    state = receipt.get("state")
    if state == "published":
        pr_url = receipt.get("pr_url")
        sink.persist(run, fence, pr_url=pr_url, summary=summary)
        if issue_page_run(run):
            return finalize_completion_comment(
                sink,
                run,
                fence,
                run,
                receipt,
                summary=summary,
                verification=verification,
                github=github,
            )
        return sink.finish(
            run,
            fence,
            "completed",
            summary=summary,
            pr_url=pr_url,
            verification=verification,
        )
    if state == "open_pr":
        if issue_page_run(run):
            return sink.finish(
                run,
                fence,
                "needs_decision",
                summary=summary,
                pr_url=receipt.get("pr_url"),
                error=(
                    "Another automation pull request is already open for this "
                    "Issue; the completion comment was not posted"
                ),
                verification=verification,
                failed_stage="publishing",
            )
        return sink.finish(
            run,
            fence,
            "skipped",
            summary="An automation pull request is already open",
            pr_url=receipt.get("pr_url"),
            verification=verification,
        )
    if state == "previously_closed":
        return sink.finish(
            run,
            fence,
            "needs_decision",
            summary="A prior proposal for this change was closed",
            verification=verification,
            failed_stage="publishing",
        )
    if state == "needs_decision":
        return sink.finish(
            run,
            fence,
            "needs_decision",
            summary=receipt.get("detail") or "Selected issue needs operator review",
            verification=verification,
            failed_stage="publishing",
        )
    if state == "needs_verification":
        return sink.finish(
            run,
            fence,
            "needs_verification",
            error="Publication response is uncertain; reconcile before retrying",
            verification=verification,
            failed_stage="publishing",
        )
    if state == "failed":
        return sink.finish(
            run,
            fence,
            "failed",
            error=receipt.get("error") or "Publication did not produce a verified result",
            verification=verification,
            failed_stage="publishing",
        )
    if state == "no_change":
        return sink.finish(
            run,
            fence,
            "no_change",
            summary=summary or "Verification passed with no committed changes",
            verification=verification,
        )
    return sink.finish(
        run,
        fence,
        "failed",
        error="Publication did not produce a verified result",
        verification=verification,
        failed_stage="publishing",
    )
