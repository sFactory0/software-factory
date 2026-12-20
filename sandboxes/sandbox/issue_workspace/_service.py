"""Repository authorization, Issue detail reads, and verification session use cases."""

from __future__ import annotations

import uuid

from sandbox.automations._models import ModelSelection, resolve_catalog_repository
from sandbox.automations._selection import (
    SIGN_IN_NOT_CONFIGURED,
    SIGN_IN_UNCHECKED,
    SelectionError,
    default_catalog,
    validate_selection,
)

from ._github import read_issue_detail
from ._implementation import start_implementation
from ._implementation_progress import read_implementation_progress
from ._models import (
    ActionName,
    ActionOutcome,
    InvalidModel,
    IssueAccessDenied,
    IssueDetail,
    IssueUnavailable,
    IssueVersion,
    SessionConflict,
    SessionProgress,
    SessionNotFound,
    VerificationSession,
    now_iso,
)
from ._store import BLOCKING_STATES, IssueWorkspaceStore

_RESTARTABLE_STATES = frozenset(
    {"ready", "failed", "needs_decision", "quota_blocked", "cancelled"}
)


class IssueWorkspaceService:
    """Reads one Issue and owns its durable verification session for a dashboard operator.

    The Repository Catalog is the repository-access boundary, so a cross-repository
    context Issue is readable when its repository is catalogued. Outside repositories
    and factory infrastructure repositories are denied by the shared resolver.
    """

    def __init__(
        self,
        catalog,
        allowed_org: str | None,
        github,
        *,
        store: IssueWorkspaceStore | None = None,
        model_catalog=None,
        sign_in_ready=None,
        baseline_factory=None,
    ):
        self.catalog = catalog
        self.allowed_org = allowed_org
        self.github = github
        self.store = store
        self.model_catalog = model_catalog
        self.sign_in_ready = sign_in_ready
        self._baseline_factory = baseline_factory or _default_baseline

    def repository(self, raw: str) -> str:
        try:
            repo, _ = resolve_catalog_repository(
                self.catalog, raw, allowed_org=self.allowed_org
            )
        except ValueError as error:
            raise IssueAccessDenied(str(error)) from None
        return repo

    def issue(self, raw_repo: str, number: int) -> IssueDetail:
        if number < 1:
            raise ValueError("Issue number must be positive")
        repo = self.repository(raw_repo)
        if self.github is None:
            raise IssueUnavailable("GitHub issue access is not configured.")
        return read_issue_detail(self.github, repo, number)

    def start_session(
        self, raw_repo: str, number: int, model: dict | ModelSelection
    ) -> VerificationSession:
        if number < 1:
            raise ValueError("Issue number must be positive")
        if self.store is None:
            raise IssueUnavailable("Issue verification storage is not configured.")
        selection = self._valid_model(model)
        repo = self.repository(raw_repo)
        if self.store is None:
            raise IssueUnavailable("Issue verification storage is not configured.")
        existing = self.store.latest(repo, number)
        if existing is not None and existing.state in BLOCKING_STATES:
            return existing
        # A ready, failed, paused, or cancelled session is history: re-verification
        # creates a new session so its reviewed baseline and answers are preserved.
        if self.github is None:
            raise IssueUnavailable("GitHub issue access is not configured.")
        detail = read_issue_detail(self.github, repo, number)
        session = VerificationSession(
            id=uuid.uuid4().hex,
            repo=detail.repo,
            number=detail.number,
            state="queued",
            issue_version=IssueVersion(
                title=detail.title,
                body=detail.body,
                labels=detail.labels,
                fingerprint=detail.fingerprint,
                updated_at=detail.updated_at,
            ),
            model=selection,
        )
        saved, _created = self.store.create_or_active(session)
        return saved

    def _can_restore_baseline(self, session: VerificationSession) -> bool:
        baseline = session.baseline
        if baseline is None or not baseline.commit:
            return False
        try:
            adapter = self._baseline_factory(self.store.db_path.parent)
            checker = getattr(adapter, "can_restore", None)
            if not callable(checker):
                return False
            return bool(checker(session.repo, baseline.commit))
        except Exception:
            return False

    def restart_session(self, session_id: str) -> VerificationSession:
        """Restart in the same session when host artifacts rebuild the baseline, else a new one."""
        if self.store is None:
            raise IssueUnavailable("Issue verification storage is not configured.")
        session = self.store.require(session_id)
        if session.state not in _RESTARTABLE_STATES or session.state in BLOCKING_STATES:
            raise SessionConflict(
                "The verification session is active or already linked to completed "
                "work; it cannot be restarted in this state"
            )
        if self._can_restore_baseline(session):
            updated = self.store.update_session(
                session.id,
                state="queued",
                restart_pending=True,
                restarted_at=now_iso(),
                thread_id=None,
                container_id=None,
                workspace_path=None,
                project_id=None,
                continue_pending=False,
                pending_round=None,
                pending_question_id=None,
                remaining_seconds=None,
                deadline_at=None,
                finished_at=None,
                claimed_at=None,
                error=None,
                failure_stage=None,
                checkout_survived=False,
                conversation_survived=False,
            )
            return self.session(updated.id)
        self.store.update_session(
            session.id,
            checkout_survived=False,
            conversation_survived=False,
            abandoned_at=session.abandoned_at or now_iso(),
        )
        if self.github is None:
            raise IssueUnavailable("GitHub issue access is not configured.")
        detail = read_issue_detail(self.github, session.repo, session.number)
        previous = session.id
        replacement = VerificationSession(
            id=uuid.uuid4().hex,
            repo=detail.repo,
            number=detail.number,
            state="queued",
            issue_version=IssueVersion(
                title=detail.title,
                body=detail.body,
                labels=detail.labels,
                fingerprint=detail.fingerprint,
                updated_at=detail.updated_at,
            ),
            model=session.model,
            previous_session_id=previous,
            history_lost=True,
            error=(
                f"Previous verification history (session {previous}) was lost and "
                "could not be rebuilt from host artifacts; started a new session "
                "without its rounds or findings."
            ),
            checkout_survived=False,
            conversation_survived=False,
        )
        saved, created = self.store.create_or_active(replacement)
        if not created:
            raise SessionConflict(
                "Another verification session is active; no new session was created"
            )
        return self.session(saved.id)

    def active_session(self, raw_repo: str, number: int) -> VerificationSession | None:
        """Return the latest saved session for the Issue, including ready history."""
        if number < 1:
            raise ValueError("Issue number must be positive")
        repo = self.repository(raw_repo)
        if self.store is None:
            raise IssueUnavailable("Issue verification storage is not configured.")
        session = self.store.latest(repo, number)
        if session is None:
            return None
        # The list route is also the page's reload path; include the durable
        # action receipts so a confirmed update survives leaving the page.
        return self.session(session.id)

    def answer_round(
        self, session_id: str, round_index: int, answers: list[dict]
    ) -> VerificationSession:
        if self.store is None:
            raise IssueUnavailable("Issue verification storage is not configured.")
        if round_index < 1:
            raise SessionConflict("The verification round is stale")
        return self.store.submit_answers(session_id, round_index, answers)

    def ask_question(self, session_id: str, text: str) -> VerificationSession:
        if self.store is None:
            raise IssueUnavailable("Issue verification storage is not configured.")
        return self.store.ask_question(session_id, text)

    def session(self, session_id: str) -> VerificationSession:
        if self.store is None:
            raise IssueUnavailable("Issue verification storage is not configured.")
        session = self.store.require(session_id)
        try:
            receipts = self.store.receipts(session_id)
        except Exception as error:
            raise IssueUnavailable(str(error)) from None
        return session.model_copy(update={"action_receipts": receipts})

    def apply_action(
        self,
        session_id: str,
        action: ActionName,
        expected_version: str,
        *,
        comment: str | None = None,
        title: str | None = None,
        body: str | None = None,
    ) -> ActionOutcome:
        """Apply one reviewed Close/Update after an explicit authenticated request."""
        from ._actions import apply_reviewed_action

        return apply_reviewed_action(
            self,
            session_id,
            action,
            expected_version,
            comment=comment,
            title=title,
            body=body,
        )

    def implement(
        self,
        session_id: str,
        orchestrator: dict,
        subagent: dict,
        brief: str | None = None,
    ) -> SessionProgress:
        return start_implementation(self, session_id, orchestrator, subagent, brief)

    def progress(self, session_id: str) -> SessionProgress:
        session = self.session(session_id)
        if session.run_id:
            return read_implementation_progress(self, session)
        return SessionProgress(session=session)

    def _valid_model(self, model: dict | ModelSelection) -> ModelSelection:
        try:
            selection = (
                model
                if isinstance(model, ModelSelection)
                else ModelSelection.model_validate(model)
            )
        except ValueError:
            raise InvalidModel(
                "Select a supported Provider, model, and Sign-in."
            ) from None
        try:
            validate_selection(
                selection,
                catalog=self._catalog,
                sign_in_ready=self.sign_in_ready,
            )
        except SelectionError as error:
            if error.problem == SIGN_IN_NOT_CONFIGURED:
                raise IssueUnavailable(
                    "Provider Sign-in readiness is not configured."
                ) from None
            if error.problem == SIGN_IN_UNCHECKED:
                raise IssueUnavailable(
                    "The selected Provider Sign-in could not be checked."
                ) from None
            raise InvalidModel(str(error)) from None
        return selection

    def _catalog(self) -> list[dict]:
        try:
            if self.model_catalog is not None:
                return list(self.model_catalog())
            return default_catalog()
        except Exception:
            raise IssueUnavailable(
                "The Provider model catalog is unavailable."
            ) from None


def _default_baseline(root_dir):
    from sandbox.host_config import github_token

    from ._baseline import GitBaseline

    return GitBaseline(root_dir, token_resolver=github_token)


__all__ = ["IssueWorkspaceService"]
