"""Durable SQLite automation state, with atomic occurrence and host-lease claims."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import secrets
import time
import uuid

from sandbox.factory_db import FactoryDatabase

from ._migration import migrate_legacy_workflows
from ._models import (
    ACTIVE_STATUS_ORDER,
    IssueDependencyGraph,
    IssueSnapshot,
    Readiness,
    RepositorySettings,
    Run,
    Task,
    now_iso,
    repository_settings_from_task,
    repository_settings_task,
)

class AutomationConflict(ValueError): pass

class AutomationStore:
    """SQLite repository. Pass a FactoryDatabase to share its durable database."""
    def __init__(self, database: FactoryDatabase | str | Path, *, clock=None):
        self.database = FactoryDatabase.coerce(database)
        self.db_path = self.database.path
        self.clock = clock or time.time
        self.database.register_schema("automations", """
            CREATE TABLE IF NOT EXISTS automation_tasks(id TEXT PRIMARY KEY, revision INTEGER NOT NULL, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS automation_snapshots(task_id TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY(task_id,revision));
            CREATE TABLE IF NOT EXISTS automation_runs(id TEXT PRIMARY KEY, task_id TEXT NOT NULL, status TEXT NOT NULL, scheduled_at TEXT, data TEXT NOT NULL, snapshot TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS automation_runs_task ON automation_runs(task_id, scheduled_at);
            CREATE INDEX IF NOT EXISTS automation_runs_status ON automation_runs(status);
            CREATE TABLE IF NOT EXISTS automation_occurrences(task_id TEXT NOT NULL, local_date TEXT NOT NULL, run_id TEXT NOT NULL, PRIMARY KEY(task_id,local_date));
            CREATE TABLE IF NOT EXISTS automation_lease(id INTEGER PRIMARY KEY CHECK(id=1), run_id TEXT, owner TEXT, fence INTEGER NOT NULL DEFAULT 0, until_at TEXT);
            INSERT OR IGNORE INTO automation_lease(id,fence) VALUES(1,0);
            CREATE TABLE IF NOT EXISTS automation_credentials(id TEXT PRIMARY KEY, digest TEXT NOT NULL, repos TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS automation_receipts(run_id TEXT PRIMARY KEY, state TEXT NOT NULL, branch TEXT, commit_sha TEXT, pr_url TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS automation_comment_receipts(run_id TEXT PRIMARY KEY, state TEXT NOT NULL, comment_id INTEGER, comment_url TEXT, detail TEXT, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS automation_proposals(repo TEXT NOT NULL, fingerprint TEXT NOT NULL, state TEXT NOT NULL, pr_url TEXT, updated_at TEXT NOT NULL, PRIMARY KEY(repo,fingerprint));
            CREATE TABLE IF NOT EXISTS automation_repository_settings(repo TEXT PRIMARY KEY, task_id TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS automation_issue_graphs(repo TEXT PRIMARY KEY, refreshed_at TEXT NOT NULL, data TEXT NOT NULL);
            """, migrate=migrate_legacy_workflows)

    @contextmanager
    def _tx(self):
        with self.database.transaction() as c:
            yield c

    @staticmethod
    def _task(row) -> Task | None:
        return Task.model_validate_json(row[0]) if row else None
    @staticmethod
    def _run(row) -> Run | None:
        return Run.model_validate_json(row[0]) if row else None

    @staticmethod
    def _inherited_publication(c, link: str | None) -> str | None:
        """Carry one publication identity through a chain of resume or restart runs."""
        if not link:
            return None
        row = c.execute("SELECT data FROM automation_runs WHERE id=?", (link,)).fetchone()
        if not row:
            return None
        target = Run.model_validate_json(row[0])
        return target.publication_id or target.id

    def create_task(self, task: Task) -> Task:
        with self._tx() as c:
            if c.execute("SELECT 1 FROM automation_tasks WHERE id=?", (task.id,)).fetchone(): raise AutomationConflict("Task already exists")
            raw = task.model_dump_json()
            c.execute("INSERT INTO automation_tasks VALUES(?,?,?)", (task.id, task.revision, raw))
            c.execute("INSERT INTO automation_snapshots VALUES(?,?,?)", (task.id, task.revision, raw))
        return task

    def save_repository_task(self, task: Task) -> Task:
        """Save the explicit repo-to-task choice while preserving immutable revisions."""
        with self._tx() as c:
            row = c.execute("SELECT task_id FROM automation_repository_settings WHERE repo=?", (task.repo.casefold(),)).fetchone()
            if row:
                current = c.execute("SELECT revision,data FROM automation_tasks WHERE id=?", (row[0],)).fetchone()
                if not current:
                    raise AutomationConflict("Repository automation mapping is invalid")
                old = Task.model_validate_json(current[1])
                saved = Task.model_validate({**old.model_dump(), **task.model_dump(), "id": old.id,
                    "revision": old.revision + 1, "enabled": False,
                    "readiness": {"ready": False, "detail": "Revision requires a new check", "checks": []},
                    "image_digest": None, "updated_at": now_iso()})
                raw = saved.model_dump_json()
                c.execute("UPDATE automation_tasks SET revision=?,data=? WHERE id=?", (saved.revision, raw, saved.id))
                c.execute("INSERT INTO automation_snapshots VALUES(?,?,?)", (saved.id, saved.revision, raw))
            else:
                saved = task
                raw = saved.model_dump_json()
                c.execute("INSERT INTO automation_tasks VALUES(?,?,?)", (saved.id, saved.revision, raw))
                c.execute("INSERT INTO automation_snapshots VALUES(?,?,?)", (saved.id, saved.revision, raw))
                c.execute("INSERT INTO automation_repository_settings VALUES(?,?)", (saved.repo.casefold(), saved.id))
            return saved

    def repository_settings(self, repo: str) -> RepositorySettings | None:
        task = self.repository_task(repo)
        return repository_settings_from_task(task) if task else None

    def save_repository_settings(self, settings: RepositorySettings) -> RepositorySettings:
        """Save shared repository configuration without creating a runnable task."""
        current = self.repository_task(settings.repo)
        task = repository_settings_task(
            settings, task_id=current.id if current else uuid.uuid4().hex)
        return repository_settings_from_task(self.save_repository_task(task))

    def repository_task(self, repo: str) -> Task | None:
        """The hidden immutable revision the host runtime snapshots for this repository."""
        with self.database.read() as c:
            row = c.execute("SELECT t.data FROM automation_repository_settings s JOIN automation_tasks t ON t.id=s.task_id WHERE s.repo=?", (repo.casefold(),)).fetchone()
        return Task.model_validate_json(row[0]) if row else None

    def issue_run_state(self, repo: str, number: int) -> tuple[Run | None, dict | None]:
        active = ACTIVE_STATUS_ORDER
        with self.database.read() as c:
            rows = c.execute("SELECT data FROM automation_runs WHERE status IN (" + ",".join("?" for _ in active) + ") ORDER BY rowid DESC", active).fetchall()
            proposal = c.execute("SELECT state,pr_url,updated_at FROM automation_proposals WHERE repo=? AND fingerprint=?", (repo.casefold(), f"issue:{number}")).fetchone()
        for row in rows:
            run = Run.model_validate_json(row[0])
            if run.issue and run.issue.repo.casefold() == repo.casefold() and run.issue.number == number:
                return run, None
        if proposal and proposal[0] == "open":
            return None, {"state": proposal[0], "pr_url": proposal[1], "updated_at": proposal[2]}
        return None, None

    def claim_issue_run(self, task: Task, issue: IssueSnapshot, *, source: str = "manual",
                        resume_of: str | None = None, restart_of: str | None = None,
                        base_commit: str | None = None, orchestrator=None,
                        subagent=None, source_session_id: str | None = None,
                        issue_authorized: bool = False,
                        verification_context: dict | None = None,
                        publication_id: str | None = None,
                        allow_open_proposal: bool = False,
                        ) -> tuple[Run | None, Run | None, dict | None]:
        """Atomically prevent duplicate issue runs and issue PRs across processes."""
        with self._tx() as c:
            active = ACTIVE_STATUS_ORDER
            rows = c.execute("SELECT data FROM automation_runs WHERE status IN (" + ",".join("?" for _ in active) + ")", active).fetchall()
            for row in rows:
                existing = Run.model_validate_json(row[0])
                if existing.issue and existing.issue.repo.casefold() == issue.repo.casefold() and existing.issue.number == issue.number:
                    return None, existing, None
            proposal = c.execute("SELECT state,pr_url,updated_at FROM automation_proposals WHERE repo=? AND fingerprint=?", (issue.repo.casefold(), f"issue:{issue.number}")).fetchone()
            if proposal and proposal[0] == "open" and not allow_open_proposal:
                return None, None, {"state": proposal[0], "pr_url": proposal[1], "updated_at": proposal[2]}
            orchestrator = task.orchestrator if orchestrator is None else orchestrator
            subagent = task.subagent if subagent is None else subagent
            snapshot = task.model_copy(update={"orchestrator": orchestrator, "subagent": subagent})
            run_id = uuid.uuid4().hex
            publication_id = publication_id or self._inherited_publication(c, resume_of or restart_of) or run_id
            run = Run(id=run_id, task_id=task.id, task_revision=task.revision,
                      source=source, resume_of=resume_of, restart_of=restart_of,
                      base_commit=base_commit, issue=issue,
                      source_session_id=source_session_id,
                      issue_authorized=issue_authorized,
                      verification_context=verification_context,
                      publication_id=publication_id,
                      orchestrator=orchestrator, subagent=subagent)
            c.execute("INSERT INTO automation_runs VALUES(?,?,?,?,?,?)", (run.id, run.task_id, run.status, run.scheduled_at, run.model_dump_json(), snapshot.model_dump_json()))
            return run, None, None

    def get_task(self, task_id: str) -> Task | None:
        with self.database.read() as c:
            row = c.execute("SELECT data FROM automation_tasks WHERE id=?", (task_id,)).fetchone()
        return self._task(row)

    def list_tasks(self) -> list[Task]:
        """Saved tasks only; repository configuration is never a runnable task."""
        with self.database.read() as c:
            rows = c.execute(
                "SELECT data FROM automation_tasks WHERE id NOT IN "
                "(SELECT task_id FROM automation_repository_settings) ORDER BY rowid DESC"
            ).fetchall()
        return [Task.model_validate_json(r[0]) for r in rows]

    def save_task(self, task: Task, expected_revision: int) -> Task:
        with self._tx() as c:
            row = c.execute("SELECT revision,data FROM automation_tasks WHERE id=?", (task.id,)).fetchone()
            if not row: raise KeyError(task.id)
            if row[0] != expected_revision: raise AutomationConflict(f"Stale task revision; current revision is {row[0]}")
            saved = Task.model_validate({**task.model_dump(), "revision": row[0]+1, "enabled": False, "readiness": {"ready": False, "detail": "Revision requires a new check", "checks": []}, "image_digest": None, "updated_at": now_iso()})
            raw = saved.model_dump_json()
            c.execute("UPDATE automation_tasks SET revision=?,data=? WHERE id=? AND revision=?", (saved.revision, raw, task.id, expected_revision))
            c.execute("INSERT INTO automation_snapshots VALUES(?,?,?)", (saved.id, saved.revision, raw))
            return saved

    def invalidate_for_runtime_check(self, task: Task) -> Task:
        """Clear readiness and the pinned image before a host runtime check runs."""
        with self._tx() as c:
            row = c.execute("SELECT revision,data FROM automation_tasks WHERE id=?", (task.id,)).fetchone()
            if row is None or row[0] != task.revision:
                raise AutomationConflict("Task revision changed before runtime check")
            current = Task.model_validate_json(row[1])
            saved = current.model_copy(update={
                "enabled": False, "image_digest": None,
                "readiness": Readiness(ready=False, detail="Runtime check queued on Factory Host", checks=[]),
            })
            c.execute("UPDATE automation_tasks SET data=? WHERE id=? AND revision=?",
                      (saved.model_dump_json(), task.id, task.revision))
            return saved

    def set_task(self, task: Task) -> Task:
        """Internal exact-revision update for checker/enable operations."""
        with self._tx() as c:
            row = c.execute("SELECT revision FROM automation_tasks WHERE id=?", (task.id,)).fetchone()
            if not row or row[0] != task.revision: raise AutomationConflict("Task revision changed")
            saved = Task.model_validate({**task.model_dump(), "updated_at": now_iso()})
            c.execute("UPDATE automation_tasks SET data=? WHERE id=?", (saved.model_dump_json(), saved.id))
            return saved

    def create_run(self, task: Task, source: str, *, scheduled_at: str | None = None, resume_of: str | None = None,
                   restart_of: str | None = None, base_commit: str | None = None,
                   orchestrator=None, subagent=None, publication_id: str | None = None) -> Run:
        orchestrator = task.orchestrator if orchestrator is None else orchestrator
        subagent = task.subagent if subagent is None else subagent
        snapshot = task.model_copy(update={"orchestrator": orchestrator, "subagent": subagent})
        with self._tx() as c:
            run_id = uuid.uuid4().hex
            publication_id = publication_id or self._inherited_publication(c, resume_of or restart_of) or run_id
            run = Run(id=run_id, task_id=task.id, task_revision=task.revision, source=source,
                      scheduled_at=scheduled_at, resume_of=resume_of, restart_of=restart_of,
                      base_commit=base_commit, publication_id=publication_id,
                      orchestrator=orchestrator, subagent=subagent)
            c.execute("INSERT INTO automation_runs VALUES(?,?,?,?,?,?)", (run.id, run.task_id, run.status, run.scheduled_at, run.model_dump_json(), snapshot.model_dump_json()))
        return run

    def get_run(self, run_id: str) -> Run | None:
        with self.database.read() as c:
            row = c.execute("SELECT data FROM automation_runs WHERE id=?", (run_id,)).fetchone()
        return self._run(row)

    def get_run_snapshot(self, run_id: str) -> Task | None:
        with self.database.read() as c:
            row = c.execute("SELECT snapshot FROM automation_runs WHERE id=?", (run_id,)).fetchone()
        return Task.model_validate_json(row[0]) if row else None

    def list_runs(self, task_id: str | None = None, limit: int = 100) -> list[Run]:
        with self.database.read() as c:
            rows = c.execute("SELECT data FROM automation_runs" + (" WHERE task_id=?" if task_id else "") + " ORDER BY rowid DESC LIMIT ?", ((task_id, limit) if task_id else (limit,))).fetchall()
        return [Run.model_validate_json(r[0]) for r in rows]

    def list_runs_by_status(self, statuses: tuple[str, ...] | list[str], *, oldest_first: bool = False) -> list[Run]:
        """Query all runs in selected states without the user-facing history limit."""
        values = tuple(statuses)
        if not values:
            return []
        placeholders = ",".join("?" for _ in values)
        order = "ASC" if oldest_first else "DESC"
        with self.database.read() as c:
            rows = c.execute(
                f"SELECT data FROM automation_runs WHERE status IN ({placeholders}) ORDER BY rowid {order}",
                values,
            ).fetchall()
        return [Run.model_validate_json(r[0]) for r in rows]

    @staticmethod
    def _lease_valid(lease, run_id: str, fence: int, now_epoch: float) -> bool:
        return bool(lease and lease[0] == run_id and lease[1] == fence
                    and lease[2] and float(lease[2]) > now_epoch)

    def assert_fence(self, run_id: str, fence: int) -> None:
        """Raise if this run no longer owns a live host lease."""
        with self.database.read() as c:
            lease = c.execute("SELECT run_id,fence,until_at FROM automation_lease WHERE id=1").fetchone()
        if not self._lease_valid(lease, run_id, fence, self.clock()):
            raise AutomationConflict("Worker lease was fenced or expired")

    def update_run(self, run_id: str, *, fence: int | None = None, **updates) -> Run:
        with self._tx() as c:
            row = c.execute("SELECT data FROM automation_runs WHERE id=?", (run_id,)).fetchone()
            if not row: raise KeyError(run_id)
            if fence is not None:
                lease = c.execute("SELECT run_id,fence,until_at FROM automation_lease WHERE id=1").fetchone()
                if not self._lease_valid(lease, run_id, fence, self.clock()):
                    raise AutomationConflict("Worker lease was fenced or expired")
            current = Run.model_validate_json(row[0])
            if "logs" in updates:
                updates["logs"] = [self._sanitize_log(line) for line in updates["logs"]][-200:]
            if "error" in updates and updates["error"]:
                updates["error"] = self._sanitize_log(updates["error"])[-2000:]
            run = Run.model_validate({**current.model_dump(), **updates})
            c.execute("UPDATE automation_runs SET status=?,data=? WHERE id=?", (run.status, run.model_dump_json(), run_id))
            return run

    def has_occurrence(self, task_id: str, local_date: str) -> bool:
        with self.database.read() as c:
            return bool(c.execute("SELECT 1 FROM automation_occurrences WHERE task_id=? AND local_date=?",
                                  (task_id, local_date)).fetchone())

    def claim_occurrence(self, task: Task, local_date: str, scheduled_at: str) -> Run | None:
        """Unique task/day claim prevents duplicate scheduler dispatch across processes."""
        with self._tx() as c:
            if c.execute("SELECT 1 FROM automation_occurrences WHERE task_id=? AND local_date=?", (task.id, local_date)).fetchone(): return None
            run_id = uuid.uuid4().hex
            run = Run(id=run_id, task_id=task.id, task_revision=task.revision, source="scheduled",
                      scheduled_at=scheduled_at, publication_id=run_id,
                      orchestrator=task.orchestrator, subagent=task.subagent)
            c.execute("INSERT INTO automation_occurrences VALUES(?,?,?)", (task.id, local_date, run.id))
            c.execute("INSERT INTO automation_runs VALUES(?,?,?,?,?,?)", (run.id, run.task_id, run.status, run.scheduled_at, run.model_dump_json(), task.model_dump_json()))
            return run

    def claim_host_lease(self, run_id: str, owner: str, now_epoch: float, ttl_seconds: int = 60) -> int | None:
        with self._tx() as c:
            row = c.execute("SELECT run_id,owner,fence,until_at FROM automation_lease WHERE id=1").fetchone()
            until = float(row[3]) if row[3] else 0
            if row[0] and until > now_epoch and row[0] != run_id: return None
            fence = row[2] + 1
            c.execute("UPDATE automation_lease SET run_id=?,owner=?,fence=?,until_at=? WHERE id=1", (run_id, owner, fence, str(now_epoch+ttl_seconds)))
            return fence

    def claim_worker_run(self, run_id: str, owner: str, now: datetime, ttl_seconds: int = 60) -> tuple[Run, int] | None:
        """Atomically claim the host lease and enter preparing, or persist grace expiry."""
        if now.tzinfo is None: raise ValueError("Worker claim time must be timezone aware")
        with self._tx() as c:
            row = c.execute("SELECT data,snapshot FROM automation_runs WHERE id=?", (run_id,)).fetchone()
            if not row: raise KeyError(run_id)
            run, snapshot = Run.model_validate_json(row[0]), Task.model_validate_json(row[1])
            if run.status != "queued": return None
            if run.source == "scheduled" and run.scheduled_at:
                due = datetime.fromisoformat(run.scheduled_at)
                if now.astimezone(due.tzinfo) > due + timedelta(minutes=snapshot.grace_minutes):
                    missed = run.model_copy(update={"status": "missed", "finished_at": now.isoformat(), "error": "Schedule grace window expired"})
                    c.execute("UPDATE automation_runs SET status='missed',data=? WHERE id=?", (missed.model_dump_json(), run_id))
                    return None
            lease = c.execute("SELECT run_id,fence,until_at FROM automation_lease WHERE id=1").fetchone()
            lease_now = self.clock()
            if lease[0] and float(lease[2] or 0) > lease_now: return None
            fence = lease[1] + 1
            c.execute("UPDATE automation_lease SET run_id=?,owner=?,fence=?,until_at=? WHERE id=1", (run_id, owner, fence, str(lease_now + ttl_seconds)))
            seconds = run.remaining_seconds if run.continue_pending and run.remaining_seconds is not None else snapshot.deadline_minutes * 60
            deadline = now + timedelta(seconds=max(0, seconds))
            if seconds <= 0:
                expired = run.model_copy(update={"status": "timed_out", "finished_at": now.isoformat(), "error": "Automation run deadline expired"})
                c.execute("UPDATE automation_runs SET status='timed_out',data=? WHERE id=?", (expired.model_dump_json(), run_id))
                return None
            preparing = run.model_copy(update={"status": "preparing", "started_at": now.isoformat(), "deadline_at": deadline.isoformat(), "remaining_seconds": None})
            c.execute("UPDATE automation_runs SET status='preparing',data=? WHERE id=?", (preparing.model_dump_json(), run_id))
            return preparing, fence

    def answer_waiting_run(self, run_id: str, request_id: str, answers: dict) -> Run:
        """Atomically queue one answer for the currently pending T3 request."""
        with self._tx() as c:
            row = c.execute("SELECT data FROM automation_runs WHERE id=?", (run_id,)).fetchone()
            if not row: raise KeyError(run_id)
            run = Run.model_validate_json(row[0])
            if run.status != "awaiting_input": raise AutomationConflict("Automation Run is not awaiting input")
            if not any(item.get("id") == request_id and item.get("state") == "pending" for item in run.pending_inputs):
                raise AutomationConflict("Input request is stale or does not belong to this run")
            answer = {"request_id": request_id, "answers": answers, "answered_at": now_iso()}
            pending = [{**item, "state": "answered"} if item.get("id") == request_id else item for item in run.pending_inputs]
            updated = run.model_copy(update={"status": "queued", "continue_pending": True,
                "input_answers": [*run.input_answers, answer], "pending_inputs": pending,
                "awaiting_input_since": None, "finished_at": None})
            c.execute("UPDATE automation_runs SET status='queued',data=? WHERE id=? AND status='awaiting_input'", (updated.model_dump_json(), run_id))
            return updated

    def release_host_lease(self, run_id: str, fence: int) -> bool:
        with self._tx() as c:
            cur = c.execute("UPDATE automation_lease SET run_id=NULL,owner=NULL,until_at=NULL WHERE id=1 AND run_id=? AND fence=?", (run_id, fence))
            return bool(cur.rowcount)

    def renew_host_lease(self, run_id: str, fence: int, now_epoch: float, ttl_seconds: int = 60) -> bool:
        """Extend a live worker's lease without changing its fencing token."""
        with self._tx() as c:
            cur = c.execute("UPDATE automation_lease SET until_at=? WHERE id=1 AND run_id=? AND fence=? AND CAST(until_at AS REAL)>?", (str(now_epoch+ttl_seconds), run_id, fence, now_epoch))
            return bool(cur.rowcount)

    @staticmethod
    def _sanitize_log(value: str) -> str:
        text = str(value)
        return re.sub(r"(?i)(authorization\s*[:=]\s*(?:bearer\s+)?|access_token[=:]\s*|refresh_token[=:]\s*|password[=:]\s*)[^\s,;]+", r"\1[REDACTED]", text)

    def append_log(self, run_id: str, line: str, *, fence: int | None = None) -> Run:
        run = self.get_run(run_id)
        if run is None: raise KeyError(run_id)
        return self.update_run(run_id, fence=fence, logs=(*run.logs, str(line))[-200:])

    def issue_credential(self, repositories: list[str]) -> tuple[str, str]:
        token, cid = secrets.token_urlsafe(32), uuid.uuid4().hex
        digest = hashlib.sha256((cid+token).encode()).hexdigest()
        with self._tx() as c: c.execute("INSERT INTO automation_credentials VALUES(?,?,?,0)", (cid,digest,json.dumps(repositories)))
        return cid, token

    def verify_credential(self, credential_id: str, token: str) -> set[str] | None:
        with self.database.read() as c:
            row = c.execute("SELECT digest,repos,revoked FROM automation_credentials WHERE id=?", (credential_id,)).fetchone()
        if not row or row[2]:
            return None
        if not secrets.compare_digest(row[0], hashlib.sha256((credential_id + token).encode()).hexdigest()):
            return None
        return {x.casefold() for x in json.loads(row[1])}

    def authorize_credential(self, credential_id: str, token: str, repo: str) -> bool:
        repos = self.verify_credential(credential_id, token)
        return bool(repos and repo.casefold() in repos)

    def revoke_credential(self, credential_id: str) -> None:
        with self._tx() as c: c.execute("UPDATE automation_credentials SET revoked=1 WHERE id=?", (credential_id,))

    def list_credentials(self) -> list[dict]:
        """Public administrative metadata; credential hashes and secrets never leave storage."""
        with self.database.read() as c:
            rows = c.execute("SELECT id,repos,revoked FROM automation_credentials ORDER BY rowid DESC").fetchall()
        return [{"id": row[0], "repositories": json.loads(row[1]), "revoked": bool(row[2])} for row in rows]

    def receipt(self, run_id: str, state: str, *, branch=None, commit_sha=None, pr_url=None, detail=None) -> None:
        with self._tx() as c: c.execute("INSERT INTO automation_receipts VALUES(?,?,?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET state=excluded.state,branch=excluded.branch,commit_sha=excluded.commit_sha,pr_url=excluded.pr_url,detail=excluded.detail", (run_id,state,branch,commit_sha,pr_url,detail))

    def get_receipt(self, run_id: str) -> dict | None:
        with self.database.read() as c:
            row = c.execute("SELECT state,branch,commit_sha,pr_url,detail FROM automation_receipts WHERE run_id=?", (run_id,)).fetchone()
        return dict(zip(("state", "branch", "commit_sha", "pr_url", "detail"), row)) if row else None

    def comment_receipt(self, run_id: str, state: str, *, comment_id=None, comment_url=None, detail=None) -> None:
        with self._tx() as c:
            c.execute(
                "INSERT INTO automation_comment_receipts VALUES(?,?,?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET "
                "state=excluded.state,comment_id=excluded.comment_id,comment_url=excluded.comment_url,detail=excluded.detail,updated_at=excluded.updated_at",
                (run_id, state, comment_id, comment_url, detail, now_iso()),
            )

    def get_comment_receipt(self, run_id: str) -> dict | None:
        with self.database.read() as c:
            row = c.execute("SELECT state,comment_id,comment_url,detail,updated_at FROM automation_comment_receipts WHERE run_id=?", (run_id,)).fetchone()
        return dict(zip(("state", "comment_id", "comment_url", "detail", "updated_at"), row)) if row else None

    def record_proposal(self, repo: str, fingerprint: str, state: str, pr_url: str | None = None) -> None:
        """Remember proposal lifecycle, including declined/closed proposals, across host restarts."""
        with self._tx() as c:
            c.execute("INSERT INTO automation_proposals VALUES(?,?,?,?,?) ON CONFLICT(repo,fingerprint) DO UPDATE SET state=excluded.state,pr_url=excluded.pr_url,updated_at=excluded.updated_at", (repo.casefold(), fingerprint, state, pr_url, now_iso()))

    def get_proposal(self, repo: str, fingerprint: str) -> dict | None:
        with self.database.read() as c:
            row = c.execute("SELECT state,pr_url,updated_at FROM automation_proposals WHERE repo=? AND fingerprint=?", (repo.casefold(), fingerprint)).fetchone()
        return dict(zip(("state", "pr_url", "updated_at"), row)) if row else None

    def close_proposals_for_pr(self, repo: str, pr_url: str, state: str) -> None:
        if state not in {"closed", "merged"}:
            raise ValueError("Invalid closed proposal state")
        with self._tx() as c:
            c.execute("UPDATE automation_proposals SET state=?,updated_at=? WHERE repo=? AND pr_url=?",
                      (state, now_iso(), repo.casefold(), pr_url))

    def open_proposal(self, repo: str) -> dict | None:
        """Return a known open proposal for a target repository, enforcing the one-open guard."""
        with self.database.read() as c:
            row = c.execute("SELECT fingerprint,pr_url,updated_at FROM automation_proposals WHERE repo=? AND state='open' ORDER BY updated_at DESC LIMIT 1", (repo.casefold(),)).fetchone()
        return dict(zip(("fingerprint", "pr_url", "updated_at"), row)) if row else None

    def save_issue_graph(self, graph: IssueDependencyGraph) -> None:
        """Replace one repository's saved graph only after a complete refresh."""
        with self._tx() as c:
            c.execute("INSERT INTO automation_issue_graphs VALUES(?,?,?) ON CONFLICT(repo) DO UPDATE SET refreshed_at=excluded.refreshed_at,data=excluded.data",
                      (graph.repo.casefold(), graph.refreshed_at, graph.model_dump_json()))

    def get_issue_graph(self, repo: str) -> IssueDependencyGraph | None:
        with self.database.read() as c:
            row = c.execute("SELECT data FROM automation_issue_graphs WHERE repo=?", (repo.casefold(),)).fetchone()
        return IssueDependencyGraph.model_validate_json(row[0]) if row else None
