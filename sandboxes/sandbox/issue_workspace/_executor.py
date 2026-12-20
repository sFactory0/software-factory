"""Durable host-side verification session executor (analysis only, never publication)."""

from __future__ import annotations

import time

from sandbox.automation_runtime._credentials import RuntimeCredentials
from sandbox.automation_runtime._dispatch import (
    continue_thread,
    dispatch,
    ensure_project,
    wait_t3_ready,
)
from sandbox.automation_runtime._docker import DockerError, RunContainer
from sandbox.automation_runtime._images import ImageChecker
from sandbox.automation_runtime._outcome import RuntimeProtocolError, inspect_attempt
from sandbox.automation_runtime._state import (
    save_meta,
    stage_task_inputs,
)
from sandbox.automations._models import Run, now_iso

from ._baseline import GitBaseline
from ._models import SessionConflict, VerificationRound, VerificationSession
from ._runtime import (
    FailedDuring,
    Stopped,
    baseline_for,
    bootstrap,
    continuation_message,
    deadline,
    discard,
    image_for,
    quiesce,
    remaining,
    reply_to_operator,
    reset_verification_runtime,
    restart_baseline,
    runtime_survival,
    stage_credentials,
)
from ._verification import (
    build_prompt,
    parse_result,
    verification_task,
)


def _host_token() -> str | None:
    from sandbox.host_config import github_token

    return github_token()


class VerificationExecutor:
    """Prepare latest main, run one selected model, and persist findings without publishing."""

    def __init__(
        self,
        factory_store,
        store,
        *,
        docker_factory=RunContainer,
        credentials_factory=RuntimeCredentials,
        checker_factory=ImageChecker,
        baseline_factory=None,
        clock=time.time,
        sleep=time.sleep,
        poll_seconds=1,
    ):
        self.factory_store, self.store = factory_store, store
        self.docker_factory = docker_factory
        self.credentials_factory = credentials_factory
        self.checker_factory = checker_factory
        self.baseline_factory = baseline_factory or (
            lambda root: GitBaseline(root, token_resolver=_host_token)
        )
        self.clock, self.sleep, self.poll_seconds = clock, sleep, poll_seconds

    def execute(self, session: VerificationSession, *, fence: int) -> dict:
        container = self.docker_factory(self.factory_store.root_dir, session.id)
        container.prepare()
        context = None
        cleaned = False
        phase = "preparation"
        restarting = bool(getattr(session, "restart_pending", False))
        recovering = False if restarting else bool(
            session.thread_id or session.baseline is not None or session.image_digest
        )
        try:
            self._check(session, fence)
            task = verification_task(session)
            if restarting:
                if session.baseline is None:
                    raise Stopped(
                        "failed",
                        "The saved verification session has no recorded baseline; start a new verification session",
                        "preparation",
                    )
                reset_verification_runtime(container)
                session = self._persist(
                    session,
                    fence,
                    restart_pending=False,
                    restarted_at=session.restarted_at or now_iso(),
                    thread_id=None,
                    container_id=None,
                    workspace_path=None,
                    project_id=None,
                    continue_pending=False,
                    pending_round=None,
                    pending_question_id=None,
                    error=session.error if session.history_lost else None,
                    failure_stage=None,
                    checkout_survived=False,
                    conversation_survived=False,
                )
            if session.thread_id:
                # A restart, answer submission, or operator question reconnects to
                # the existing thread. It never re-clones or resets the baseline.
                if not session.image_digest:
                    raise Stopped(
                        "failed",
                        "The saved verification runtime has no prepared image; Restart to rebuild or start a new verification session",
                        "preparation",
                    )
                if session.baseline is None or not any(container.workspace.iterdir()):
                    raise Stopped(
                        "needs_decision",
                        "The saved verification workspace is unavailable; Restart rebuilds it from the recorded main commit or starts an honest new session",
                        "preparation",
                    )
                context, selection = self._credentials(
                    session, task, container, fence, recovering=recovering
                )
                container.ensure_started(session.image_digest)
                phase = "execution"
                wait_t3_ready(
                    container,
                    lambda: self._check(session, fence),
                    lambda: self._remaining(session),
                    self.sleep,
                )
                project = ensure_project(container)
                thread_id = session.thread_id
                if session.continue_pending:
                    message_id, prompt = continuation_message(session)
                    t3_run = continue_thread(
                        container,
                        thread_id,
                        message_id,
                        selection,
                        prompt,
                        self._save_meta,
                    )
                else:
                    thread_id, t3_run = self._dispatch_initial(
                        session, container, project, selection
                    )
                session = self._persist(
                    session,
                    fence,
                    state="verifying",
                    thread_id=thread_id,
                    container_id=container.name,
                    workspace_path=str(container.workspace),
                    project_id=project,
                )
            else:
                image = self._image(session, task)
                if restarting:
                    baseline = restart_baseline(
                        self.baseline_factory,
                        self.factory_store.root_dir,
                        session,
                        container,
                    )
                else:
                    baseline = self._baseline(session, container, image, fence)
                session = self._persist(
                    session,
                    fence,
                    state="preparing",
                    image_digest=image,
                    baseline=baseline,
                    **(
                        {"checkout_survived": True, "conversation_survived": False}
                        if restarting
                        else {}
                    ),
                )
                session = session.model_copy(update={"baseline": baseline})
                container.make_accessible()
                bootstrap(
                    container,
                    image,
                    session,
                    self.clock,
                    lambda: self._check(session, fence),
                )
                self._check(session, fence)
                stage_task_inputs(task, container)
                context, selection = self._credentials(
                    session, task, container, fence, recovering=recovering
                )
                container.start(image)
                phase = "execution"
                wait_t3_ready(
                    container,
                    lambda: self._check(session, fence),
                    lambda: self._remaining(session),
                    self.sleep,
                )
                project = ensure_project(container)
                thread_id, t3_run = self._dispatch_initial(
                    session, container, project, selection
                )
                session = self._persist(
                    session,
                    fence,
                    state="verifying",
                    thread_id=thread_id,
                    container_id=container.name,
                    workspace_path=str(container.workspace),
                    project_id=project,
                    continue_pending=False,
                    **(
                        {"conversation_survived": session.conversation_survived}
                        if restarting
                        else {}
                    ),
                )
            projection = self._wait(session, fence, container, thread_id, t3_run)
            updates, cleaned = self._settle(
                session, fence, container, context, projection, t3_run
            )
            return updates
        except SessionConflict:
            raise
        except Stopped as stop:
            cleaned = discard(container, context)
            return self._finish(
                session,
                fence,
                stop.state,
                container=container,
                error=stop.detail,
                failure_stage=stop.stage,
                deadline_at=None,
            )
        except FailedDuring as error:
            cleaned = discard(container, context)
            return self._finish(
                session,
                fence,
                "failed",
                container=container,
                failure_stage=error.stage,
                error=error.detail,
                deadline_at=None,
            )
        except (DockerError, RuntimeProtocolError, ValueError, OSError) as error:
            cleaned = discard(container, context)
            return self._finish(
                session,
                fence,
                "failed",
                container=container,
                failure_stage=phase,
                error=f"Verification runtime failed: {type(error).__name__}: {error}"[
                    :2000
                ],
                deadline_at=None,
            )
        finally:
            if not cleaned:
                try:
                    discard(container, context)
                except Exception:
                    pass

    def _image(self, session, task):
        return image_for(self.checker_factory, self.factory_store.root_dir, task)

    def _baseline(self, session, container, image, fence):
        return baseline_for(
            self.baseline_factory,
            self.factory_store.root_dir,
            session,
            container,
            image,
            self.clock,
            lambda: self._check(session, fence),
        )

    def _credentials(self, session, task, container, fence, *, recovering=False):
        return stage_credentials(
            self.factory_store,
            self.credentials_factory,
            session,
            task,
            container,
            self.clock,
            lambda: self._check(session, fence),
            recovering=recovering,
        )

    def _dispatch_initial(self, session, container, project, selection):
        run = Run(
            id=session.id,
            task_id="issue-verification",
            task_revision=1,
            source="manual",
            status="preparing",
            deadline_at=session.deadline_at,
        )
        return dispatch(
            container,
            run,
            0,
            project,
            None,
            selection,
            build_prompt(session),
            self._save_meta,
        )

    def _settle(self, session, fence, container, context, projection, t3_run):
        outcome = inspect_attempt(projection, t3_run)
        if outcome.quota_exhausted:
            discard(container, context)
            return (
                self._finish(
                    session,
                    fence,
                    "quota_blocked",
                    container=container,
                    error="The selected Provider quota was exhausted; no model was substituted",
                    deadline_at=None,
                    remaining_seconds=self._remaining(session),
                ),
                True,
            )
        if outcome.status == "cancelled":
            discard(container, context)
            return (
                self._finish(
                    session,
                    fence,
                    "cancelled",
                    container=container,
                    error="Verification was cancelled",
                    deadline_at=None,
                ),
                True,
            )
        if outcome.status != "completed":
            discard(container, context)
            return (
                self._finish(
                    session,
                    fence,
                    "failed",
                    container=container,
                    failure_stage="execution",
                    error="The verification attempt did not complete successfully",
                    deadline_at=None,
                ),
                True,
            )
        round_index = len(session.rounds) + 1
        try:
            findings = parse_result(projection, t3_run, round_index)
        except ValueError as error:
            discard(container, context)
            return (
                self._finish(
                    session,
                    fence,
                    "failed",
                    container=container,
                    failure_stage="execution",
                    error=str(error),
                    deadline_at=None,
                ),
                True,
            )
        answered = reply_to_operator(session, findings)
        seconds = self._remaining(session)
        if findings.questions:
            opened = VerificationRound(
                index=round_index,
                state="awaiting",
                questions=findings.questions,
                findings=findings.model_copy(update={"questions": []}),
                created_at=now_iso(),
            )
            quiesce(container, context)
            return (
                self._finish(
                    session,
                    fence,
                    "awaiting_answers",
                    container=container,
                    findings=findings,
                    rounds=[*session.rounds, opened],
                    operator_questions=answered,
                    verified_at=now_iso(),
                    finished_at=None,
                    continue_pending=False,
                    pending_round=None,
                    pending_question_id=None,
                    remaining_seconds=seconds,
                    deadline_at=None,
                ),
                True,
            )
        discard(container, context)
        return (
            self._finish(
                session,
                fence,
                "ready",
                container=container,
                findings=findings,
                operator_questions=answered,
                verified_at=now_iso(),
                continue_pending=False,
                pending_round=None,
                pending_question_id=None,
                remaining_seconds=seconds,
                deadline_at=None,
            ),
            True,
        )

    def _wait(self, session, fence, container, thread_id, t3_run):
        while True:
            self._check(session, fence)
            projection = container.projection(thread_id)
            outcome = inspect_attempt(projection, t3_run)
            if outcome.needs_input:
                raise FailedDuring(
                    "execution",
                    "The verification model requested interactive input; answer questions through the saved round",
                )
            if outcome.terminal:
                return projection
            self.sleep(min(self.poll_seconds, max(0.05, self._remaining(session))))

    def _check(self, session, fence):
        current = self.store.get(session.id)
        if current is None:
            raise Stopped("failed", "Verification session disappeared")
        if current.state == "cancelled":
            raise Stopped("cancelled", "Verification session was cancelled")
        if self.clock() >= self._deadline(session):
            raise Stopped("failed", "Verification session deadline expired")
        self.store.assert_fence(session.id, fence)

    def _persist(self, session, fence, **updates):
        return self.store.update_session(session.id, fence=fence, **updates)

    def _finish(self, session, fence, state, *, container=None, **updates):
        if state in {"ready", "failed", "cancelled"}:
            updates.setdefault("finished_at", now_iso())
        if container is not None:
            for key, value in runtime_survival(container, session).items():
                updates.setdefault(key, value)
        self.store.update_session(session.id, fence=fence, state=state, **updates)
        return {"state": state, **updates}

    def _remaining(self, session):
        return remaining(session, self.clock)

    @staticmethod
    def _deadline(session):
        return deadline(session)

    _save_meta = staticmethod(save_meta)
