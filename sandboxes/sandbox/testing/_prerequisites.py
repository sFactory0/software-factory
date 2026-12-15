"""Readiness checks; callers can inject checks without external calls."""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Callable

from ._registry import PREREQUISITES

FIXTURE_REPOSITORY_NAME = "automation-e2e-fixture"


class PrerequisiteChecker:
    def __init__(self, store, checks: dict[str, Callable[[], bool]] | None = None):
        self.store = store
        self.checks = checks or {}

    def check(self, key: str) -> dict:
        if key not in PREREQUISITES:
            return {"key": key, "status": "unknown", "detail": "Unknown prerequisite"}
        try:
            value = self.checks[key]() if key in self.checks else self._owned_fact(key)
        except Exception:
            value = None
        status = "ready" if value is True else "missing" if value is False else "unknown"
        declaration = PREREQUISITES[key]
        return {"key": key, "status": status, "detail": declaration.detail, "action": declaration.action}

    def _owned_fact(self, key):
        if key == "opencode_sign_in":
            from sandbox.opencode import is_available
            return is_available(store=self.store)
        if key == "github_access":
            from sandbox.host_config import github_token
            return bool(github_token())
        if key == "fixture_repository":
            from sandbox.host_config import github_org
            org = github_org()
            if not org:
                return None
            wanted = f"{org}/{FIXTURE_REPOSITORY_NAME}".lower()
            catalog = self.store.get_repo_catalog(reload=False)
            return any(str(getattr(repo, "full_name", "")).lower() == wanted for repo in (catalog.repos or []))
        if key == "testing_worker":
            return self.store_presence()[0]
        if key == "runner_image":
            return self.store_presence()[1]
        return None

    def store_presence(self):
        with self.store.database.read() as conn:
            row = conn.execute("SELECT last_seen_at, runner_image FROM test_worker_presence ORDER BY last_seen_at DESC LIMIT 1").fetchone()
        if not row:
            return False, False
        try:
            fresh = (datetime.now(timezone.utc) - datetime.fromisoformat(row[0])).total_seconds() <= 60
        except (ValueError, TypeError):
            fresh = False
        return fresh, fresh and bool(row[1])
