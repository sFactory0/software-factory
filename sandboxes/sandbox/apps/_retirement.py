"""One-time destructive retirement of removed Core Factory Stack features (ADR 0225, ADR 0226, ADR 0239, #1140 Q2).

The removed features owned SQLite tables in ``factory.db``, singleton rows in its ``singletons`` table and host
state directories beside it. Starting the backend against an existing database drops those tables, deletes those
singleton rows, retired records and snapshot datasets and paths once; unrelated Factory state is untouched and the
operation is idempotent.
"""

from __future__ import annotations

from pathlib import Path
import shutil

from sandbox.factory_db import FactoryDatabase

RETIRED_TABLES = (
    "decisions",
    "automation_runtime_checks",
    "automation_tasks",
    "automation_snapshots",
    "automation_runs",
    "automation_occurrences",
    "automation_lease",
    "automation_credentials",
    "automation_receipts",
    "automation_comment_receipts",
    "automation_proposals",
    "automation_repository_settings",
    "automation_issue_graphs",
    "issue_verification_sessions",
    "issue_verification_action_receipts",
    "test_runs",
    "test_worker_presence",
    "issue_drafts",
    "sign_in_working_copies",
)

# Singleton rows of removed features. No code reads the Model Fallback row any more (ADR 0239 decision 6),
# and the Google Drive backup record is retired under issue #1140 Q2.
RETIRED_SINGLETONS = ("model_fallback", "scratchpad_catalog", "drive_backup")

RETIRED_STATE_PATHS = (
    "automations",
    "testing-reports",
    "testing-state",
    "automation-worker.heartbeat",
    "automation-worker.lock",
    ".drive-backup.key",
)

RETIRED_STATE_PREFIXES = (
    ".drive-backup-",
    ".drive-restore-",
    ".drive-restore-upload-",
)


def retire_removed_features(database: FactoryDatabase, root_dir: Path) -> None:
    """Drop retired SQLite tables, delete retired rows, and delete their host state directories and files."""
    with database.transaction() as conn:
        existing = {
            str(row[0])
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        for table in RETIRED_TABLES:
            if table in existing:
                conn.execute(f'DROP TABLE "{table}"')
        if "singletons" in existing:
            for name in RETIRED_SINGLETONS:
                conn.execute("DELETE FROM singletons WHERE name = ?", (name,))
        if "factory_project_records" in existing:
            conn.execute("DELETE FROM factory_project_records WHERE substr(path, 1, 4) = 'raw/'")
        if "provider_snapshots" in existing:
            conn.execute("DELETE FROM provider_snapshots WHERE dataset = ?", ("github-open-issues",))
    root = Path(root_dir)
    for relative in RETIRED_STATE_PATHS:
        _remove_path(root / relative)
    if root.is_dir():
        for child in list(root.iterdir()):
            if child.name.startswith(RETIRED_STATE_PREFIXES):
                _remove_path(child)


def _remove_path(target: Path) -> None:
    if target.is_dir() and not target.is_symlink():
        shutil.rmtree(target)
    elif target.exists() or target.is_symlink():
        target.unlink()


__all__ = [
    "RETIRED_SINGLETONS",
    "RETIRED_STATE_PATHS",
    "RETIRED_STATE_PREFIXES",
    "RETIRED_TABLES",
    "retire_removed_features",
]
