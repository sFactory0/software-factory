"""Agent Feedback persistence: idempotent submissions, paged reads, triage and deletion (contract sections 2 to 4)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from sandbox.decisions._models import DecisionValidationError, assert_no_secrets
from sandbox.factory_db import FactoryDatabase

from ._models import (
    PAGE_SIZE,
    REPORT_ID_PREFIX,
    AgentFeedbackConflictError,
    AgentFeedbackNotFoundError,
    AgentFeedbackValidationError,
    FeedbackReceipt,
    FeedbackReport,
    FeedbackReportPage,
    FeedbackReportView,
    TriageStatus,
)
from ._rows import REPORT_COLUMNS, SCHEMA, report_view
from ._time import ist_label, utc_now_iso


def canonical_json(value: Any) -> str:
    """Sorted keys and no whitespace, so equal reports serialize to identical text."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class _Prepared:
    """One validated, screened report ready to write: its key, stored JSON and digest."""

    idempotency_key: str
    stored: str
    digest: str


def _free_text(payload: dict[str, Any]) -> list[tuple[str, str]]:
    """Every string in a validated report, provenance included, named for a refusal message."""
    found: list[tuple[str, str]] = []
    for name, value in payload.items():
        if isinstance(value, str):
            found.append((name, value))
        elif isinstance(value, dict):
            found.extend((f"{name}.{key}", item) for key, item in value.items() if isinstance(item, str))
    return found


def screen_text(fields: list[tuple[str, str]], *, label: str, known_secrets: tuple[str, ...] = ()) -> None:
    """Refuse free text that holds a credential, using the Decisions secret screen (contract section 2)."""
    for name, text in fields:
        try:
            assert_no_secrets(text, where=name, known_secrets=known_secrets)
        except DecisionValidationError:
            raise AgentFeedbackValidationError(
                f"{label} field '{name}' cannot contain a credential or secret value."
            ) from None


def _prepare(report: FeedbackReport, position: int, known_secrets: tuple[str, ...]) -> _Prepared:
    payload = report.model_dump(mode="json")
    screen_text(_free_text(payload), label=f"Report {position + 1}", known_secrets=known_secrets)
    stored = canonical_json(payload)
    return _Prepared(report.idempotency_key, stored, hashlib.sha256(stored.encode("utf-8")).hexdigest())


def _receipt(
    key: str, outcome: Literal["created", "replayed"], report_id: str, created_at: str
) -> FeedbackReceipt:
    return FeedbackReceipt(
        idempotency_key=key,
        outcome=outcome,
        report_id=report_id,
        created_at=created_at,
        created_at_ist=ist_label(created_at),
    )


def _new_report_id(conn: sqlite3.Connection) -> str:
    """A fresh `afr-` id that no report or earlier receipt already uses."""
    for _ in range(8):
        candidate = f"{REPORT_ID_PREFIX}{uuid.uuid4().hex[:12]}"
        taken = conn.execute(
            "SELECT 1 FROM agent_feedback_reports WHERE id=? "
            "UNION ALL SELECT 1 FROM agent_feedback_receipts WHERE report_id=?",
            (candidate, candidate),
        ).fetchone()
        if taken is None:
            return candidate
    raise RuntimeError("Could not allocate a unique agent feedback report id.")


class AgentFeedbackStore:
    """Writes and reads `agent_feedback_reports` and `agent_feedback_receipts` in `factory.db`."""

    def __init__(self, database: FactoryDatabase | Path | str) -> None:
        self.database = FactoryDatabase.coerce(database)
        self.database.register_schema("agent_feedback", SCHEMA)

    def submit_batch(
        self,
        reports: list[FeedbackReport],
        *,
        credential_id: str,
        known_secrets: tuple[str, ...] = (),
    ) -> list[FeedbackReceipt]:
        """Validate and screen every report first, then write the batch in one transaction.

        Replay and conflict checks run inside that transaction. Any refusal raises before the commit,
        so nothing from the batch persists.
        """
        prepared = [_prepare(report, index, known_secrets) for index, report in enumerate(reports)]
        if not prepared:
            return []
        with self.database.transaction() as conn:
            return [self._submit_one(conn, item, credential_id) for item in prepared]

    def _submit_one(self, conn: sqlite3.Connection, item: _Prepared, credential_id: str) -> FeedbackReceipt:
        """Replay an identical earlier submission, refuse a reused key with other content, or insert the report."""
        earlier = conn.execute(
            "SELECT payload_sha256, report_id, created_at FROM agent_feedback_receipts WHERE idempotency_key=?",
            (item.idempotency_key,),
        ).fetchone()
        if earlier is not None:
            if earlier["payload_sha256"] != item.digest:
                raise AgentFeedbackConflictError(
                    f"Idempotency key '{item.idempotency_key}' was already used for a different report."
                )
            return _receipt(item.idempotency_key, "replayed", earlier["report_id"], earlier["created_at"])
        report_id = _new_report_id(conn)
        created_at = utc_now_iso()
        conn.execute(
            "INSERT INTO agent_feedback_reports(id, status, created_at, triaged_at, resolution_note, credential_id, payload) "
            "VALUES (?, 'open', ?, NULL, NULL, ?, ?)",
            (report_id, created_at, credential_id, item.stored),
        )
        conn.execute(
            "INSERT INTO agent_feedback_receipts(idempotency_key, payload_sha256, report_id, created_at) "
            "VALUES (?, ?, ?, ?)",
            (item.idempotency_key, item.digest, report_id, created_at),
        )
        return _receipt(item.idempotency_key, "created", report_id, created_at)

    def list_page(self, page: int) -> FeedbackReportPage:
        """One page of reports, newest first. A page past the end is empty; `pages` is 0 when nothing is stored."""
        if page < 1:
            raise AgentFeedbackValidationError("page must be 1 or greater.")
        with self.database.read() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM agent_feedback_reports").fetchone()[0])
            offset = (page - 1) * PAGE_SIZE
            rows: list[sqlite3.Row] = []
            if offset < total:
                rows = conn.execute(
                    f"SELECT {REPORT_COLUMNS} FROM agent_feedback_reports "
                    "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                    (PAGE_SIZE, offset),
                ).fetchall()
        return FeedbackReportPage(
            page=page,
            page_size=PAGE_SIZE,
            total=total,
            pages=(total + PAGE_SIZE - 1) // PAGE_SIZE,
            reports=[report_view(row) for row in rows],
        )

    def triage(
        self,
        report_id: str,
        *,
        status: TriageStatus,
        resolution_note: str,
        known_secrets: tuple[str, ...] = (),
    ) -> FeedbackReportView:
        """Resolve or dismiss an open report. The update is compare-and-set on `status = 'open'`."""
        screen_text([("resolution_note", resolution_note)], label="Triage", known_secrets=known_secrets)
        triaged_at = utc_now_iso()
        with self.database.transaction() as conn:
            cursor = conn.execute(
                "UPDATE agent_feedback_reports SET status=?, triaged_at=?, resolution_note=? "
                "WHERE id=? AND status='open'",
                (status, triaged_at, resolution_note, report_id),
            )
            if cursor.rowcount != 1:
                current = conn.execute(
                    "SELECT status FROM agent_feedback_reports WHERE id=?", (report_id,)
                ).fetchone()
                if current is None:
                    raise AgentFeedbackNotFoundError(f"Agent feedback report '{report_id}' was not found.")
                raise AgentFeedbackConflictError(
                    f"Agent feedback report '{report_id}' is {current['status']}, not open."
                )
            row = conn.execute(
                f"SELECT {REPORT_COLUMNS} FROM agent_feedback_reports WHERE id=?", (report_id,)
            ).fetchone()
            return report_view(row)

    def delete(self, report_id: str) -> None:
        """Remove the report row only. Receipts stay, so a retry of its submission replays and never recreates it."""
        with self.database.transaction() as conn:
            cursor = conn.execute("DELETE FROM agent_feedback_reports WHERE id=?", (report_id,))
            if cursor.rowcount != 1:
                raise AgentFeedbackNotFoundError(f"Agent feedback report '{report_id}' was not found.")


def default_agent_feedback_store() -> AgentFeedbackStore:
    """The one live Agent Feedback store: the Factory Host or Local Factory `factory.db`."""
    from sandbox.apps._store import get_default_store

    return AgentFeedbackStore(get_default_store().database)


__all__ = ["AgentFeedbackStore", "default_agent_feedback_store"]
