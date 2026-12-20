"""Resume and explicit Restart for Automation Runs with honest artifact verification."""

from __future__ import annotations

from ._models import RESUMABLE_STATUSES, now_iso
from ._recovery import (
    RecoveryInspection,
    host_artifact_base,
    host_artifact_reference,
    inspection_updates,
    inspect_host_recovery,
    recorded_base,
    resume_unavailable_message,
)


def _comment_only(service, run) -> bool:
    if not run.issue:
        return False
    issue_page = bool(run.issue_authorized or run.source_session_id)
    receipt = service.store.get_receipt(run.publication_id or run.id)
    return bool(issue_page and receipt and receipt.get("state") == "published")


def _inspect(service, run) -> RecoveryInspection:
    verifier = getattr(service, "recovery_verifier", None)
    if verifier is not None:
        return verifier(run) if callable(verifier) else verifier.verify(run)
    return inspect_host_recovery(
        service.store.db_path.parent,
        run,
        sandbox_checker=getattr(service, "sandbox_verifier", None),
    )


def _reject_unavailable(service, run, inspection: RecoveryInspection) -> None:
    message = resume_unavailable_message(inspection)
    service.store.update_run(
        run.id,
        status="interrupted",
        error=message,
        summary=f"Resume unavailable from {run.status}; preserved host artifacts are not resumable",
        finished_at=run.finished_at or now_iso(),
        abandoned_at=run.abandoned_at or now_iso(),
        **inspection_updates(inspection),
    )
    raise ValueError(message)


def _base_facts(service, run, *, inspection=None, restart=False) -> dict:
    base = (
        run.base_commit
        or recorded_base(service.store.db_path.parent, run.id)
        or host_artifact_base(service.store.db_path.parent, run.id)
    )
    updates = {
        "execution_location": run.execution_location,
        "sandbox_id": run.sandbox_id,
        "sandbox_name": run.sandbox_name,
        "sandbox_profile": run.sandbox_profile,
        "base_commit": base,
    }
    if inspection is not None:
        updates.update(inspection_updates(inspection))
    elif restart:
        path, head = host_artifact_reference(service.store.db_path.parent, run.id)
        updates.update(
            {
                "checkout_survived": None,
                "conversation_survived": False,
                "artifact_path": path or run.artifact_path,
                "artifact_head": head or run.artifact_head,
            }
        )
    return updates


def _relink_session(service, run, successor) -> None:
    if not run.source_session_id:
        return
    try:
        from sandbox.issue_workspace._implementation_progress import session_state_for_run
        from sandbox.issue_workspace._store import IssueWorkspaceStore

        sessions = IssueWorkspaceStore(service.store.database, automations=service.store)
        session = sessions.get(run.source_session_id)
        if session is None:
            return
        sessions.update_session(
            session.id,
            run_id=successor.id,
            state=session_state_for_run(successor.status),
            error=None,
            failure_stage=None,
            finished_at=None,
            deadline_at=None,
            checkout_survived=successor.checkout_survived,
            conversation_survived=successor.conversation_survived,
        )
    except Exception:
        pass


def _continue_run(service, run, *, source: str, inspection=None) -> object:
    comment_only = _comment_only(service, run)
    facts = _base_facts(service, run, inspection=inspection, restart=source == "restart")
    snapshot = service.store.get_run_snapshot(run.id)
    if snapshot is None:
        raise KeyError(run.id)
    if run.issue is None:
        if source == "resume":
            created = service.store.create_run(
                snapshot,
                "resume",
                resume_of=run.id,
                orchestrator=run.orchestrator,
                subagent=run.subagent,
                publication_id=run.publication_id or run.id,
            )
        else:
            created = service.store.create_run(
                snapshot,
                "restart",
                restart_of=run.id,
                orchestrator=run.orchestrator,
                subagent=run.subagent,
                publication_id=run.publication_id or run.id,
            )
        return service.store.update_run(created.id, **facts)
    if service.github is None:
        raise ValueError(
            "GitHub issue access is unavailable; the issue run cannot be resumed safely"
        )
    issue_page = bool(run.issue_authorized or run.source_session_id)
    current_issue = run.issue
    if not comment_only:
        current_issue = service.github.issue_snapshot(
            snapshot, run.issue.number, authorized=issue_page
        )
        if current_issue.status != "ready":
            raise ValueError(
                "The selected issue is no longer ready; review its blockers and ready-for-agent label"
            )
        if current_issue.fingerprint != run.issue.fingerprint:
            raise ValueError(
                "Issue specification changed; review the updated issue and start a new run"
            )
        guarded = service.github.open_pr_guard(snapshot, issue=current_issue)
        if guarded:
            raise ValueError(
                "An existing automation pull request must be reconciled before resuming this issue"
            )
    kwargs = {
        "source": source,
        "orchestrator": run.orchestrator,
        "subagent": run.subagent,
        "source_session_id": run.source_session_id,
        "issue_authorized": run.issue_authorized,
        "verification_context": run.verification_context,
        "publication_id": run.publication_id or run.id,
        "allow_open_proposal": comment_only,
        "base_commit": facts.get("base_commit"),
    }
    if source == "resume":
        kwargs["resume_of"] = run.id
    else:
        kwargs["restart_of"] = run.id
    resumed, existing, proposal = service.store.claim_issue_run(
        snapshot, current_issue, **kwargs
    )
    if existing:
        return existing
    if proposal:
        raise ValueError("An automation pull request is already open for this issue")
    updated = service.store.update_run(resumed.id, **facts)
    if not comment_only:
        _relink_session(service, run, updated)
    return updated


def resume_run(service, run_id: str):
    """Queue one verified resume, or only the missing comment for a partial publication."""
    run = service._run(run_id)
    if run.status not in RESUMABLE_STATUSES:
        raise ValueError(f"Run in {run.status} state cannot be resumed")
    if not _comment_only(service, run):
        inspection = _inspect(service, run)
        if not inspection.resumable:
            _reject_unavailable(service, run, inspection)
    else:
        inspection = None
    return _continue_run(service, run, source="resume", inspection=inspection)


def restart_run(service, run_id: str):
    """Explicit Restart from the preserved host bundle/base with the same publication identity."""
    run = service._run(run_id)
    if run.status not in RESUMABLE_STATUSES:
        raise ValueError(f"Run in {run.status} state cannot be restarted")
    if not _comment_only(service, run):
        facts = _base_facts(service, run, restart=True)
        if not facts.get("base_commit") and not facts.get("artifact_path"):
            raise ValueError(
                "Restart is unavailable: no recorded base commit or preserved host "
                "bundle exists for this run. No restart was queued."
            )
    return _continue_run(service, run, source="restart")
