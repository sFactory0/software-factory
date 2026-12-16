"""Table shape and row mapping for the Agent Feedback tables in `factory.db` (contract section 4)."""

from __future__ import annotations

import json
import sqlite3

from ._models import FeedbackProvenance, FeedbackReportView
from ._time import ist_label

SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_feedback_reports(
  id TEXT PRIMARY KEY,
  status TEXT NOT NULL CHECK (status IN ('open','resolved','dismissed')),
  created_at TEXT NOT NULL,
  triaged_at TEXT,
  resolution_note TEXT,
  credential_id TEXT NOT NULL,
  payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS agent_feedback_reports_created ON agent_feedback_reports(created_at DESC, id DESC);
CREATE TABLE IF NOT EXISTS agent_feedback_receipts(
  idempotency_key TEXT PRIMARY KEY,
  payload_sha256 TEXT NOT NULL,
  report_id TEXT NOT NULL,
  created_at TEXT NOT NULL
);
"""

REPORT_COLUMNS = "id, status, created_at, triaged_at, resolution_note, credential_id, payload"


def report_view(row: sqlite3.Row) -> FeedbackReportView:
    """Build the inbox view from a report row; the validated report lives in `payload`."""
    payload = json.loads(row["payload"])
    return FeedbackReportView(
        id=row["id"],
        type=payload["type"],
        category=payload["category"],
        title=payload["title"],
        status=row["status"],
        observation=payload["observation"],
        expected_behavior=payload.get("expected_behavior"),
        impact=payload["impact"],
        suspected_cause=payload.get("suspected_cause"),
        evidence=payload.get("evidence"),
        recommendation=payload.get("recommendation"),
        observed_at=payload.get("observed_at"),
        provenance=FeedbackProvenance.model_validate(payload["provenance"]),
        credential_id=row["credential_id"],
        created_at=row["created_at"],
        created_at_ist=ist_label(row["created_at"]),
        triaged_at=row["triaged_at"],
        resolution_note=row["resolution_note"],
    )
