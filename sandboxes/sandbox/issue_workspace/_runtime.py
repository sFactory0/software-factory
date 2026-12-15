"""Container, workspace, and credential preparation for verification sessions."""

from __future__ import annotations

from datetime import datetime

from sandbox.automation_runtime._attempt_support import quota_identity
from sandbox.automation_runtime._credentials import OrchestrationSpecUnavailable
from sandbox.automation_runtime._state import verification_tail


class Stopped(RuntimeError):
    """Finish the session in a user-visible state instead of continuing execution."""

    def __init__(self, state: str, detail: str, stage: str | None = None):
        self.state, self.detail, self.stage = state, detail, stage


class FailedDuring(RuntimeError):
    def __init__(self, stage: str, detail: str):
        self.stage, self.detail = stage, detail


def deadline(session) -> float:
    return (
        datetime.fromisoformat(session.deadline_at).timestamp()
        if session.deadline_at
        else float("inf")
    )


def remaining(session, clock) -> int:
    return max(1, int(deadline(session) - clock()))


def image_for(checker_factory, root_dir, task) -> str:
    checker = checker_factory(root_dir)
    checked = checker.check(task)
    readiness = checked.get("readiness") or {}
    image = checked.get("image_digest")
    if not readiness.get("ready") or not image:
        raise Stopped("failed", preparation_detail(readiness), "preparation")
    preflight = checker.preflight(task, image)
    if not (preflight.get("readiness") or {}).get("ready"):
        raise Stopped(
            "failed",
            preparation_detail(preflight.get("readiness") or {}),
            "preparation",
        )
    return image


def workspace_head(container, image, session, clock, check) -> str | None:
    result = container.stage(
        image,
        ["git", "-C", "/workspace", "rev-parse", "HEAD"],
        timeout=min(60, remaining(session, clock)),
        check_cancel=check,
    )
    if result.returncode:
        return None
    return (result.stdout or "").strip() or None


def baseline_for(baseline_factory, root_dir, session, container, image, clock, check):
    """Resolve the frozen main baseline, or reuse an interrupted checked-out workspace."""
    if any(container.workspace.iterdir()):
        if session.baseline is None:
            raise Stopped(
                "needs_decision",
                "An interrupted verification workspace exists without a recorded main baseline; "
                "choose Verify again to start a new session",
                "preparation",
            )
        head = workspace_head(container, image, session, clock, check)
        if head is None:
            raise Stopped(
                "needs_decision",
                "The interrupted verification workspace cannot be verified against its recorded "
                "main commit; choose Verify again to start a new session",
                "preparation",
            )
        if head != session.baseline.commit:
            raise Stopped(
                "failed",
                "The interrupted verification workspace does not match the recorded main commit; "
                "choose Verify again to start a new session",
                "preparation",
            )
        return session.baseline
    if session.baseline is not None:
        raise Stopped(
            "needs_decision",
            "The saved verification workspace is unavailable; choose Verify again to start a new session",
            "preparation",
        )
    try:
        return baseline_factory(root_dir).prepare(session.repo, container.workspace)
    except Exception as error:
        raise Stopped("failed", preparation_message(error), "preparation") from None


def bootstrap(container, image, session, clock, check) -> None:
    result = container.stage(
        image,
        ["repo-bootstrap", "--directory", "/workspace", "--include", "python"],
        timeout=min(900, remaining(session, clock)),
        check_cancel=check,
    )
    if result.returncode:
        tail = verification_tail(result)
        raise Stopped(
            "failed",
            "Repository dependency preparation failed" + (f": {tail}" if tail else ""),
            "preparation",
        )


def stage_credentials(
    factory_store,
    credentials_factory,
    session,
    task,
    container,
    clock,
    check,
    *,
    recovering: bool = False,
):
    try:
        context = credentials_factory(
            factory_store,
            task,
            session.id,
            container.state,
            remaining(session, clock),
            recovering=recovering,
        )
        credentials = context.__enter__()
    except OrchestrationSpecUnavailable:
        raise Stopped(
            "needs_decision",
            "The Factory Backend cannot supply the effective Orchestration Spec",
        ) from None
    problem: tuple[str, str] | None = None
    selection = None
    if credentials.unavailable:
        problem = (
            "needs_decision",
            "The selected Provider Sign-in is unavailable; choose another Sign-in",
        )
    elif quota_identity(credentials, session.model) in set(
        getattr(credentials, "exhausted_quotas", ())
    ):
        problem = (
            "quota_blocked",
            "The selected Provider quota is blocked until it resets",
        )
    else:
        try:
            selection = credentials.selection(session.model)
        except Exception:
            problem = (
                "needs_decision",
                "The selected Provider Sign-in could not be staged",
            )
    if problem is not None:
        quiesce(container, context)
        raise Stopped(*problem)
    return context, selection


def discard(container, context) -> bool:
    try:
        container.stop()
    except Exception:
        if context is not None and hasattr(context, "retain_reservations"):
            context.retain_reservations()
        raise
    if context is not None:
        try:
            context.save()
        finally:
            context.__exit__(None, None, None)
    try:
        container.remove()
    except Exception:
        pass
    return True


def quiesce(container, context) -> None:
    try:
        container.stop()
    except Exception:
        if context is not None and hasattr(context, "retain_reservations"):
            context.retain_reservations()
        raise
    if context is not None:
        try:
            context.save()
        finally:
            context.__exit__(None, None, None)


def preparation_detail(readiness: dict) -> str:
    detail = str(readiness.get("detail") or "Runtime image preparation failed")
    failed = [
        check.get("name")
        for check in readiness.get("checks", [])
        if isinstance(check, dict) and not check.get("ok")
    ]
    return (
        f"Preparation failed for {', '.join(failed)}: {detail}" if failed else detail
    )[:2000]


def preparation_message(error: Exception) -> str:
    text = str(error).strip() or type(error).__name__
    return f"Latest main preparation failed: {text}"[:2000]
