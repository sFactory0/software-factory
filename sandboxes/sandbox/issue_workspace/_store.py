"""Durable Issue Verification Session state in the Factory Host SQLite database."""

from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from sandbox.automations._models import RUN_LIFECYCLE
from sandbox.automations._store import AutomationStore
from sandbox.factory_db import FactoryDatabase

from ._models import (
    OperatorQuestion,
    SessionConflict,
    SessionNotFound,
    VerificationAnswer,
    VerificationSession,
    now_iso,
)
from ._receipts import ActionReceiptMixin

# States that own (or are about to own) a verification run. Starting another
# session while one of these is current would duplicate work, so POST /sessions
# returns the current session. Ready and paused states are history from which a
# new session may be started (concern: a changed main or unavailable model).
# Verification-only states come first; a run-backed state is blocking whenever
# its run is active, so the guard follows the one Run lifecycle table.
_VERIFICATION_BLOCKING_STATES = (
    "queued",
    "preparing",
    "verifying",
    "awaiting_answers",
)
BLOCKING_STATES = tuple(
    dict.fromkeys(
        (
            *_VERIFICATION_BLOCKING_STATES,
            *(row.session_state for row in RUN_LIFECYCLE if row.active),
        )
    )
)


class IssueWorkspaceStore(ActionReceiptMixin):
    """Sessions share ``factory.db`` with automations and its host lease row."""

    def __init__(
        self,
        database: FactoryDatabase | str | Path,
        *,
        automations: AutomationStore | None = None,
        clock=None,
        deadline_minutes: int = 90,
    ):
        if automations is not None:
            self.automations = automations
            self.database = automations.database
        else:
            self.database = FactoryDatabase.coerce(database)
            self.automations = AutomationStore(self.database)
        self.db_path = self.database.path
        self.clock = clock or time.time
        self.deadline_minutes = deadline_minutes
        self.database.register_schema("issue_workspace", """
                CREATE TABLE IF NOT EXISTS issue_verification_sessions(
                    id TEXT PRIMARY KEY,
                    repo TEXT NOT NULL,
                    number INTEGER NOT NULL,
                    state TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    data TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS issue_verification_sessions_issue
                    ON issue_verification_sessions(repo, number, state);
                CREATE INDEX IF NOT EXISTS issue_verification_sessions_state
                    ON issue_verification_sessions(state);
                """)
        self._register_action_tables()

    @contextmanager
    def _tx(self):
        with self.database.transaction() as c:
            yield c

    def latest(self, repo: str, number: int) -> VerificationSession | None:
        """Return the most recently created session for the Issue, in any state."""
        with self.database.read() as c:
            row = c.execute(
                "SELECT data FROM issue_verification_sessions WHERE repo=? AND number=? "
                "ORDER BY rowid DESC LIMIT 1",
                (repo.casefold(), number),
            ).fetchone()
        return VerificationSession.model_validate_json(row[0]) if row else None

    def create_or_active(
        self, session: VerificationSession
    ) -> tuple[VerificationSession, bool]:
        """Return the one blocking session for the Issue, or insert this queued session."""
        with self._tx() as c:
            row = c.execute(
                "SELECT data FROM issue_verification_sessions WHERE repo=? AND number=? "
                "ORDER BY rowid DESC LIMIT 1",
                (session.repo.casefold(), session.number),
            ).fetchone()
            existing = VerificationSession.model_validate_json(row[0]) if row else None
            if existing is not None and existing.state in BLOCKING_STATES:
                return existing, False
            c.execute(
                "INSERT INTO issue_verification_sessions VALUES(?,?,?,?,?,?,?)",
                (
                    session.id,
                    session.repo.casefold(),
                    session.number,
                    session.state,
                    session.created_at,
                    session.updated_at,
                    session.model_dump_json(),
                ),
            )
            return session, True

    def get(self, session_id: str) -> VerificationSession | None:
        with self.database.read() as c:
            row = c.execute(
                "SELECT data FROM issue_verification_sessions WHERE id=?", (session_id,)
            ).fetchone()
        return VerificationSession.model_validate_json(row[0]) if row else None

    def require(self, session_id: str) -> VerificationSession:
        session = self.get(session_id)
        if session is None:
            raise SessionNotFound("Issue Verification Session was not found")
        return session

    def claim_queued(self, owner: str, now: datetime, ttl_seconds: int = 60):
        """Atomically take the host lease and enter preparing for one queued session."""
        if now.tzinfo is None:
            raise ValueError("Session claim time must be timezone aware")
        now_epoch = now.timestamp()
        with self._tx() as c:
            rows = c.execute(
                "SELECT data FROM issue_verification_sessions WHERE state='queued' "
                "ORDER BY rowid LIMIT 50"
            ).fetchall()
            for row in rows:
                session = VerificationSession.model_validate_json(row[0])
                lease = c.execute(
                    "SELECT run_id,owner,fence,until_at FROM automation_lease WHERE id=1"
                ).fetchone()
                held_until = float(lease[3] or 0) if lease else 0
                if (
                    lease
                    and lease[0]
                    and held_until > now_epoch
                    and lease[0] != session.id
                ):
                    return None
                fence = (lease[2] if lease else 0) + 1
                seconds = (
                    session.remaining_seconds
                    if session.continue_pending
                    and session.remaining_seconds is not None
                    else self.deadline_minutes * 60
                )
                deadline = now + timedelta(seconds=max(1, int(seconds)))
                c.execute(
                    "UPDATE automation_lease SET run_id=?,owner=?,fence=?,until_at=? WHERE id=1",
                    (session.id, owner, fence, str(now_epoch + ttl_seconds)),
                )
                claimed = session.model_copy(
                    update={
                        "state": "preparing",
                        "claimed_at": now.isoformat(),
                        "deadline_at": deadline.isoformat(),
                        "error": session.error if session.history_lost else None,
                        "failure_stage": None,
                        "updated_at": now_iso(),
                    }
                )
                changed = c.execute(
                    "UPDATE issue_verification_sessions SET state=?,updated_at=?,data=? "
                    "WHERE id=? AND state='queued'",
                    (
                        claimed.state,
                        claimed.updated_at,
                        claimed.model_dump_json(),
                        claimed.id,
                    ),
                )
                if changed.rowcount:
                    return claimed, fence
                c.execute(
                    "UPDATE automation_lease SET run_id=NULL,owner=NULL,until_at=NULL "
                    "WHERE id=1 AND run_id=? AND fence=?",
                    (session.id, fence),
                )
        return None

    def update_session(
        self, session_id: str, *, fence: int | None = None, **updates
    ) -> VerificationSession:
        with self._tx() as c:
            row = c.execute(
                "SELECT data FROM issue_verification_sessions WHERE id=?", (session_id,)
            ).fetchone()
            if not row:
                raise SessionNotFound("Issue Verification Session was not found")
            if fence is not None:
                self._assert_fence(c, session_id, fence)
            current = VerificationSession.model_validate_json(row[0])
            updates.setdefault("updated_at", now_iso())
            updated = VerificationSession.model_validate(
                {**current.model_dump(), **updates}
            )
            c.execute(
                "UPDATE issue_verification_sessions SET state=?,updated_at=?,data=? WHERE id=?",
                (
                    updated.state,
                    updated.updated_at,
                    updated.model_dump_json(),
                    session_id,
                ),
            )
            return updated

    def submit_answers(
        self,
        session_id: str,
        round_index: int,
        answers: list[dict],
    ) -> VerificationSession:
        """Atomically answer every question in the awaiting round and queue one continuation."""
        with self._tx() as c:
            row = c.execute(
                "SELECT data FROM issue_verification_sessions WHERE id=?", (session_id,)
            ).fetchone()
            if not row:
                raise SessionNotFound("Issue Verification Session was not found")
            session = VerificationSession.model_validate_json(row[0])
            submitted_round = next(
                (
                    item
                    for item in session.rounds
                    if item.index == round_index and item.state == "submitted"
                ),
                None,
            )
            if submitted_round is not None:
                raise SessionConflict("The verification round was already submitted")
            if session.state != "awaiting_answers":
                raise SessionConflict(
                    "The verification session is not awaiting answers"
                )
            if not session.rounds:
                raise SessionConflict("The verification session has no open round")
            active = session.rounds[-1]
            if active.index != round_index or active.state != "awaiting":
                raise SessionConflict("The verification round is stale")

            by_id = {question.id: question for question in active.questions}
            seen: set[str] = set()
            accepted: dict[str, VerificationAnswer] = {}
            for item in answers:
                question_id = str(item.get("question_id") or "")
                if question_id in seen:
                    raise SessionConflict(
                        "Each verification question may be answered only once"
                    )
                seen.add(question_id)
                question = by_id.get(question_id)
                if question is None:
                    raise SessionConflict(
                        f"The verification round does not contain question {question_id}"
                    )
                mode = item.get("mode")
                if mode == "yes":
                    text = question.recommended_answer
                elif mode == "custom":
                    text = str(item.get("custom_answer") or "").strip()
                    if not text:
                        raise SessionConflict(
                            "A Custom Answer must contain nonempty operator text"
                        )
                else:
                    raise SessionConflict(
                        "Each answer must choose Yes or Custom Answer"
                    )
                accepted[question_id] = VerificationAnswer(mode=mode, text=text)
            missing = [
                question.id
                for question in active.questions
                if question.id not in accepted
            ]
            if missing:
                raise SessionConflict(
                    "Every question in the verification round must be answered"
                )

            answered = [
                question.model_copy(
                    update={
                        "state": "answered",
                        "answer": accepted[question.id],
                    }
                )
                for question in active.questions
            ]
            closed_round = active.model_copy(
                update={
                    "state": "submitted",
                    "questions": answered,
                    "submitted_at": now_iso(),
                }
            )
            updated = self._write(
                c,
                session,
                {
                    "state": "queued",
                    "rounds": [*session.rounds[:-1], closed_round],
                    "continue_pending": True,
                    "pending_round": round_index,
                    "pending_question_id": None,
                    "remaining_seconds": self._remaining_seconds(session),
                    "deadline_at": None,
                    "finished_at": None,
                    "error": None,
                    "failure_stage": None,
                },
            )
            return updated

    def ask_question(self, session_id: str, text: str) -> VerificationSession:
        """Queue one operator-originated question for a ready verification session."""
        question_text = text.strip()
        with self._tx() as c:
            row = c.execute(
                "SELECT data FROM issue_verification_sessions WHERE id=?", (session_id,)
            ).fetchone()
            if not row:
                raise SessionNotFound("Issue Verification Session was not found")
            session = VerificationSession.model_validate_json(row[0])
            if any(item.state == "awaiting" for item in session.rounds):
                raise SessionConflict(
                    "Answer the current verification round before asking another question"
                )
            if session.state != "ready":
                raise SessionConflict(
                    "An operator question requires ready verification findings"
                )
            if not question_text:
                raise SessionConflict("Operator question text must not be empty")
            question = OperatorQuestion(
                id=uuid.uuid4().hex,
                text=question_text[:4000],
            )
            return self._write(
                c,
                session,
                {
                    "state": "queued",
                    "operator_questions": [*session.operator_questions, question],
                    "continue_pending": True,
                    "pending_question_id": question.id,
                    "pending_round": None,
                    "remaining_seconds": self._remaining_seconds(session),
                    "deadline_at": None,
                    "finished_at": None,
                    "error": None,
                    "failure_stage": None,
                },
            )

    def _write(
        self, c, session: VerificationSession, updates: dict
    ) -> VerificationSession:
        updates.setdefault("updated_at", now_iso())
        updated = VerificationSession.model_validate(
            {**session.model_dump(), **updates}
        )
        c.execute(
            "UPDATE issue_verification_sessions SET state=?,updated_at=?,data=? WHERE id=?",
            (
                updated.state,
                updated.updated_at,
                updated.model_dump_json(),
                session.id,
            ),
        )
        return updated

    def _remaining_seconds(self, session: VerificationSession) -> int | None:
        if session.deadline_at:
            try:
                deadline = datetime.fromisoformat(session.deadline_at).timestamp()
                return max(1, int(deadline - self.clock()))
            except (TypeError, ValueError):
                pass
        return session.remaining_seconds

    def assert_fence(self, session_id: str, fence: int) -> None:
        with self.database.read() as c:
            self._assert_fence(c, session_id, fence)

    def _assert_fence(self, c, session_id: str, fence: int) -> None:
        lease = c.execute(
            "SELECT run_id,fence,until_at FROM automation_lease WHERE id=1"
        ).fetchone()
        if (
            not lease
            or lease[0] != session_id
            or lease[1] != fence
            or not lease[2]
            or float(lease[2]) <= self.clock()
        ):
            raise SessionConflict("Verification worker lease was fenced or expired")

    def release(self, session_id: str, fence: int) -> bool:
        return self.automations.release_host_lease(session_id, fence)

    def recover_incomplete(self) -> int:
        """Requeue sessions left preparing/verifying by a stopped host worker.

        Runtime identity (thread, container, workspace) and any queued continuation
        stay on the session, so the next claim reconnects to the same thread instead
        of preparing a fresh workspace over a populated checkout.
        """
        with self._tx() as c:
            rows = c.execute(
                "SELECT data FROM issue_verification_sessions "
                "WHERE state IN ('preparing','verifying')"
            ).fetchall()
            for row in rows:
                session = VerificationSession.model_validate_json(row[0])
                recovered = session.model_copy(
                    update={
                        "state": "queued",
                        "claimed_at": None,
                        "deadline_at": None,
                        "remaining_seconds": self._remaining_seconds(session),
                        "error": session.error if session.history_lost else None,
                        "failure_stage": None,
                        "updated_at": now_iso(),
                    }
                )
                c.execute(
                    "UPDATE issue_verification_sessions SET state='queued',updated_at=?,data=? "
                    "WHERE id=? AND state IN ('preparing','verifying')",
                    (recovered.updated_at, recovered.model_dump_json(), recovered.id),
                )
            return len(rows)
