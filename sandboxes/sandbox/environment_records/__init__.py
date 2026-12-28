"""Repository environment records kept on the Factory Host (``env/<repo>/``).

The removed Project Adoption code owned the earlier adoption routes. This package keeps only the
repository environment records that sandbox launches, ``push-repo-env``/``pull-repo-env``, ``deploy-app``
and the Secrets Store cutover still use. Paths outside ``env/`` and the retired feature, comparison and
per-app Vercel record names are refused and never read or written.
"""

from __future__ import annotations

from ._record_routes import router as project_records_router
from ._record_store import (
    ProjectRecordStore,
    default_project_record_store,
)
from ._remote_store import (
    PROJECT_RECORD_API,
    RemoteProjectRecordStore,
    open_project_record_store,
)
from ._sandbox_guard import inside_sandbox
from ._validation import RecordPathError, validate_repo_name

__all__ = [
    "PROJECT_RECORD_API",
    "ProjectRecordStore",
    "RecordPathError",
    "RemoteProjectRecordStore",
    "default_project_record_store",
    "inside_sandbox",
    "open_project_record_store",
    "project_records_router",
    "validate_repo_name",
]
