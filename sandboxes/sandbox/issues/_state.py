"""Serialized Issue Draft transitions backed by FactoryStateStore SQLite."""

from uuid import uuid4

from ._models import DraftConflict, DraftFields, IssueDraft, IssueImprovement


class IssueStateMixin:
    """Single-record atomic draft edits, publication reservations, and receipts."""

    def _db_get_issue_draft(self, conn, draft_id: str) -> IssueDraft | None:
        row = conn.execute("SELECT data_json FROM issue_drafts WHERE id = ?", (draft_id,)).fetchone()
        return self._parse_model(row[0], IssueDraft, f"issue draft {draft_id}") if row else None

    def _db_put_issue_draft(self, conn, record: IssueDraft) -> IssueDraft:
        from sandbox.apps._models import utc_now_iso

        updated = record.model_copy(update={"updated_at": utc_now_iso()})
        conn.execute(
            """
            INSERT INTO issue_drafts (id, status, version, attempt_id, updated_at, data_json)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                status = excluded.status,
                version = excluded.version,
                attempt_id = excluded.attempt_id,
                updated_at = excluded.updated_at,
                data_json = excluded.data_json
            """,
            (
                updated.id,
                updated.status,
                updated.version,
                updated.attempt_id,
                updated.updated_at,
                updated.model_dump_json(),
            ),
        )
        return updated

    def list_issue_drafts(self):
        with self._tx(read_only=True) as conn:
            rows = conn.execute(
                "SELECT id, data_json FROM issue_drafts WHERE status NOT IN ('published', 'discarded') ORDER BY updated_at DESC"
            ).fetchall()
            records = [self._parse_model(raw, IssueDraft, f"issue draft {did}") for did, raw in rows]
            return sorted(records, key=lambda r: r.updated_at, reverse=True)

    def get_issue_draft(self, draft_id):
        try:
            self._validate_id(draft_id)
        except ValueError as exc:
            raise KeyError("Issue Draft not found") from exc
        with self._tx(read_only=True) as conn:
            record = self._db_get_issue_draft(conn, draft_id)
        if record is None:
            raise KeyError("Issue Draft not found")
        return record

    def create_issue_draft(self, fields):
        from sandbox.apps._models import utc_now_iso

        record = IssueDraft(
            **DraftFields.model_validate(fields).model_dump(),
            id=uuid4().hex,
            updated_at=utc_now_iso(),
        )
        with self._tx() as conn:
            return self._db_put_issue_draft(conn, record)

    def _change_issue(self, draft_id, version, change):
        self._validate_id(draft_id)
        with self._tx() as conn:
            current = self._db_get_issue_draft(conn, draft_id)
            if current is None:
                raise KeyError("Issue Draft not found")
            if current.version != version or current.status != "draft":
                raise DraftConflict("Draft changed or publication is reserved. Reload to review the saved version.")
            result = change(current.model_copy(deep=True))
            result.version = current.version + 1
            return self._db_put_issue_draft(conn, result)

    def save_issue_draft(self, draft_id, version, fields):
        values = DraftFields.model_validate(fields)

        def change(record):
            retargeted = (values.repo, values.kind) != (record.repo, record.kind)
            raw_changed = values.raw_text != record.raw_text
            record = record.model_copy(update=values.model_dump())
            if retargeted or raw_changed:
                record.improved = False
                record.questions = []
                record.acknowledge_unknowns = False
                record.template = ""
            return record

        return self._change_issue(draft_id, version, change)

    def apply_issue_improvement(self, draft_id, version, result, model, template):
        improved = IssueImprovement.model_validate(result)

        def change(record):
            if record.kind != "auto" and improved.kind != record.kind:
                raise ValueError("AI changed the selected issue type")
            record.kind = improved.kind
            record.title = improved.title
            record.body = improved.body
            record.questions = improved.questions
            record.improved = True
            record.acknowledge_unknowns = False
            record.model = model
            record.template = template
            return record

        return self._change_issue(draft_id, version, change)

    def discard_issue_draft(self, draft_id, version):
        def change(record):
            record.status = "discarded"
            return record

        return self._change_issue(draft_id, version, change)

    def claim_issue_publication(self, draft_id, version):
        with self._tx() as conn:
            current = self._db_get_issue_draft(conn, draft_id)
            if current is None:
                raise KeyError("Issue Draft not found")
            if current.status in {"publishing", "unknown", "published"}:
                return current, False

            def change(record):
                if not record.improved or record.kind == "auto" or not record.title.strip() or not record.body.strip():
                    raise ValueError("Improve and review a non-empty title and body before creating the issue")
                if record.questions and not record.acknowledge_unknowns:
                    raise ValueError("Answer follow-up questions and Improve, or acknowledge the remaining unknowns")
                record.status = "publishing"
                record.attempt_id = uuid4().hex
                record.error = None
                return record

            return self._change_issue(draft_id, version, change), True

    def finish_issue_publication(self, draft_id, attempt_id, outcome, issue=None, error=None):
        self._validate_id(draft_id)
        with self._tx() as conn:
            record = self._db_get_issue_draft(conn, draft_id)
            if record is None:
                raise KeyError("Issue Draft not found")
            if record.status == "published":
                return record
            if record.attempt_id != attempt_id or record.status not in {"publishing", "unknown"}:
                raise DraftConflict("Publication attempt is no longer current")
            if outcome not in {"published", "draft", "unknown"}:
                raise ValueError("Invalid publication outcome")
            record.status = outcome
            record.error = error
            if issue:
                record.issue_url = issue["html_url"]
                record.issue_number = issue["number"]
            record.version += 1
            return self._db_put_issue_draft(conn, record)
