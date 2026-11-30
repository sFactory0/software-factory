"""SQLite-backed state persistence for Factory Apps, Launches, Primes, Quotas, Codex, and Issues."""

from __future__ import annotations

import logging
from pathlib import Path
import threading
from typing import Any, Callable

from ._coordination import StateTransitions
from ._github_repos import RepositoryCatalogCache
from ._models import FactoryAppRecord, LaunchRequestRecord, PrimeSandboxRecord, derive_app_slug, utc_now_iso
from ._scratchpad_cache import (
    CachedScratchpadNote,
    ScratchpadCatalogCache,
    ScratchpadSection,
    apply_scratchpad_body,
    apply_scratchpad_commit,
    apply_scratchpad_delete,
    merge_refreshed_scratchpad_catalog,
)
from ._sqlite import LOCAL_STATE_FALLBACK_DIR, SqlStateMixin
from sandbox.codex_login import CodexStateMixin
from sandbox.claude_login import ClaudeStateMixin
from sandbox.issues import IssueStateMixin
from sandbox.quotas import QuotaStateMixin
from sandbox.writing_model import FactorySettingsMixin

logger = logging.getLogger(__name__)


class FactoryStateStore(
    SqlStateMixin,
    StateTransitions,
    QuotaStateMixin,
    CodexStateMixin,
    ClaudeStateMixin,
    IssueStateMixin,
    FactorySettingsMixin,
):
    """Thread-safe WAL SQLite persistence for Factory Backend domain state."""

    def __init__(
        self,
        root_dir: Path | str | None = None,
        volume: Any | None = None,
        db_path: Path | str | None = None,
    ) -> None:
        self.volume = volume
        self._init_sqlite(root_dir=root_dir, db_path=db_path)

    def save_app(self, app: FactoryAppRecord) -> FactoryAppRecord:
        """Persists a FactoryAppRecord atomically."""
        self._validate_id(app.app_id)
        with self._tx() as conn:
            updated = app.model_copy(update={"updated_at": utc_now_iso()})
            self._db_put_app(conn, updated)
            return updated

    def get_app(self, app_id: str, *, reload: bool = True) -> FactoryAppRecord | None:
        """Loads a FactoryAppRecord by ID, returning None if missing or invalid."""
        del reload
        try:
            self._validate_id(app_id)
        except ValueError:
            return None
        with self._tx(read_only=True) as conn:
            return self._db_get_app(conn, app_id)

    def update_app(self, app_id: str, **updates: Any) -> FactoryAppRecord:
        """Applies field updates to a FactoryAppRecord inside a write transaction."""
        self._validate_id(app_id)
        with self._tx() as conn:
            current = self._db_get_app(conn, app_id)
            if current is None:
                raise KeyError(f"Factory App '{app_id}' not found.")
            updated = current.model_copy(update={**updates, "updated_at": utc_now_iso()})
            self._db_put_app(conn, updated)
            return updated

    def update_app_if_current_request(
        self,
        app_id: str,
        request_id: str,
        **updates: Any,
    ) -> FactoryAppRecord | None:
        """Conditionally updates FactoryAppRecord only when latest_request_id matches request_id."""
        try:
            self._validate_id(app_id)
        except ValueError:
            return None
        with self._tx() as conn:
            current = self._db_get_app(conn, app_id)
            if current is None or current.latest_request_id != request_id:
                return None
            updated = current.model_copy(update={**updates, "updated_at": utc_now_iso()})
            self._db_put_app(conn, updated)
            return updated

    def list_apps(self, *, reload: bool = True) -> list[FactoryAppRecord]:
        """Lists all FactoryAppRecord entries ordered newest created_at first."""
        del reload
        with self._tx(read_only=True) as conn:
            rows = conn.execute("SELECT app_id, data_json FROM apps ORDER BY created_at DESC").fetchall()
            items = [self._parse_model(raw, FactoryAppRecord, f"app {app_id}") for app_id, raw in rows]
            items.sort(key=lambda item: item.created_at, reverse=True)
            return items

    def delete_app(self, app_id: str) -> bool:
        """Deletes a FactoryAppRecord and its associated Launch Request rows atomically."""
        try:
            self._validate_id(app_id)
        except ValueError:
            return False
        with self._tx() as conn:
            conn.execute("DELETE FROM launches WHERE app_id = ?", (app_id,))
            cur = conn.execute("DELETE FROM apps WHERE app_id = ?", (app_id,))
            return cur.rowcount > 0

    def save_launch(self, launch: LaunchRequestRecord) -> LaunchRequestRecord:
        """Persists a LaunchRequestRecord atomically."""
        self._validate_id(launch.request_id)
        with self._tx() as conn:
            updated = launch.model_copy(update={"updated_at": utc_now_iso()})
            self._db_put_launch(conn, updated)
            return updated

    def get_launch(self, request_id: str, *, reload: bool = True) -> LaunchRequestRecord | None:
        """Loads a LaunchRequestRecord, scrubbing any expired #token= handoff URL in memory."""
        del reload
        try:
            self._validate_id(request_id)
        except ValueError:
            return None
        with self._tx(read_only=True) as conn:
            record = self._db_get_launch(conn, request_id)
        if record is None:
            return None
        scrubbed, _ = record.scrub_expired_handoff()
        return scrubbed

    def update_launch(self, request_id: str, **updates: Any) -> LaunchRequestRecord:
        """Applies field updates to a LaunchRequestRecord atomically."""
        return self.modify_launch(
            request_id,
            lambda cur: cur.model_copy(update={**updates, "updated_at": utc_now_iso()}),
        )

    def modify_launch(
        self,
        request_id: str,
        fn: Callable[[LaunchRequestRecord], LaunchRequestRecord],
    ) -> LaunchRequestRecord:
        """Transforms a LaunchRequestRecord inside an atomic BEGIN IMMEDIATE transaction."""
        self._validate_id(request_id)
        with self._tx() as conn:
            current = self._db_get_launch(conn, request_id)
            if current is None:
                raise KeyError(f"Launch Request '{request_id}' not found.")
            updated = fn(current)
            if updated.updated_at == current.updated_at:
                updated = updated.model_copy(update={"updated_at": utc_now_iso()})
            self._db_put_launch(conn, updated)
            return updated

    def create_app_and_launch(
        self,
        app: FactoryAppRecord,
        launch: LaunchRequestRecord,
    ) -> tuple[FactoryAppRecord, LaunchRequestRecord]:
        """Atomically writes a FactoryAppRecord and LaunchRequestRecord in one transaction."""
        self._validate_id(app.app_id)
        self._validate_id(launch.request_id)
        with self._tx() as conn:
            if self._db_get_app(conn, app.app_id) is None:
                slugs = {row[0] for row in conn.execute("SELECT slug FROM apps").fetchall()}
                app = app.model_copy(update={"slug": derive_app_slug(app.prompt, app.slug, existing_slugs=slugs)})
            now = utc_now_iso()
            saved_app = app.model_copy(update={"updated_at": now})
            saved_launch = launch.model_copy(update={"updated_at": now})
            self._db_put_app(conn, saved_app)
            self._db_put_launch(conn, saved_launch)
            return saved_app, saved_launch

    def save_prime(self, prime: PrimeSandboxRecord) -> PrimeSandboxRecord:
        """Persists a PrimeSandboxRecord atomically."""
        self._validate_id(prime.prime_key)
        with self._tx() as conn:
            updated = prime.model_copy(update={"updated_at": utc_now_iso()})
            self._db_put_prime(conn, updated)
            return updated

    def get_prime(self, prime_key: str, *, reload: bool = True) -> PrimeSandboxRecord | None:
        """Loads a PrimeSandboxRecord by compatibility key, returning None if missing or invalid."""
        del reload
        try:
            self._validate_id(prime_key)
        except ValueError:
            return None
        with self._tx(read_only=True) as conn:
            return self._db_get_prime(conn, prime_key)

    def modify_prime(
        self,
        prime_key: str,
        fn: Callable[[PrimeSandboxRecord | None], PrimeSandboxRecord | None],
    ) -> PrimeSandboxRecord | None:
        """Atomically transforms (or initializes) a PrimeSandboxRecord inside a write transaction."""
        self._validate_id(prime_key)
        with self._tx() as conn:
            current = self._db_get_prime(conn, prime_key)
            updated = fn(current)
            if updated is None:
                return None
            if current is None or updated.updated_at == current.updated_at:
                updated = updated.model_copy(update={"updated_at": utc_now_iso()})
            self._db_put_prime(conn, updated)
            return updated

    def list_primes(self, *, reload: bool = True) -> list[PrimeSandboxRecord]:
        """Lists all PrimeSandboxRecord entries ordered newest updated_at first."""
        del reload
        with self._tx(read_only=True) as conn:
            rows = conn.execute("SELECT prime_key, data_json FROM primes ORDER BY updated_at DESC").fetchall()
            items = [self._parse_model(raw, PrimeSandboxRecord, f"prime {pk}") for pk, raw in rows]
            items.sort(key=lambda item: item.updated_at, reverse=True)
            return items

    def list_apps_and_primes(self) -> tuple[list[FactoryAppRecord], list[PrimeSandboxRecord]]:
        """Lists FactoryAppRecord and PrimeSandboxRecord entries in a single snapshot transaction."""
        with self._tx(read_only=True):
            return self.list_apps(reload=False), self.list_primes(reload=False)

    def delete_prime(self, prime_key: str) -> bool:
        """Deletes a PrimeSandboxRecord by compatibility key if present."""
        try:
            self._validate_id(prime_key)
        except ValueError:
            return False
        with self._tx() as conn:
            cur = conn.execute("DELETE FROM primes WHERE prime_key = ?", (prime_key,))
            return cur.rowcount > 0

    def get_repo_catalog(self, *, reload: bool = True) -> RepositoryCatalogCache:
        """Loads the cached GitHub repository catalog without hitting the GitHub API."""
        del reload
        with self._tx(read_only=True) as conn:
            return self._db_get_singleton(conn, "github_repos", RepositoryCatalogCache) or RepositoryCatalogCache()

    def save_repo_catalog(self, catalog: RepositoryCatalogCache) -> RepositoryCatalogCache:
        """Persists the Repository Catalog Cache atomically."""
        with self._tx() as conn:
            self._db_put_singleton(conn, "github_repos", catalog)
            return catalog

    def get_scratchpad_catalog(self, *, reload: bool = True) -> ScratchpadCatalogCache:
        """Loads the cached Scratchpad catalog without querying GitHub."""
        del reload
        with self._tx(read_only=True) as conn:
            return (
                self._db_get_singleton(conn, "scratchpad_catalog", ScratchpadCatalogCache)
                or ScratchpadCatalogCache()
            )

    def _mutate_scratchpad_catalog(
        self,
        transform: Callable[[ScratchpadCatalogCache], ScratchpadCatalogCache],
    ) -> ScratchpadCatalogCache:
        with self._tx() as conn:
            current = (
                self._db_get_singleton(conn, "scratchpad_catalog", ScratchpadCatalogCache)
                or ScratchpadCatalogCache()
            )
            updated = transform(current)
            self._db_put_singleton(conn, "scratchpad_catalog", updated)
            return updated

    def save_scratchpad_catalog(
        self,
        config_repo: str,
        refreshed_at: str,
        raw: list[CachedScratchpadNote],
    ) -> ScratchpadCatalogCache:
        """Persists the refreshed Raw list while retaining valid matching-SHA body caches."""
        return self._mutate_scratchpad_catalog(
            lambda cur: merge_refreshed_scratchpad_catalog(cur, config_repo, refreshed_at, raw)
        )

    def record_scratchpad_commit(
        self,
        config_repo: str,
        note: CachedScratchpadNote,
        content: str,
    ) -> ScratchpadCatalogCache:
        """Records a newly committed Raw note and its body in the Scratchpad Catalog Cache."""
        return self._mutate_scratchpad_catalog(
            lambda cur: apply_scratchpad_commit(cur, config_repo, note, content)
        )

    def cache_scratchpad_body(
        self,
        config_repo: str,
        note: CachedScratchpadNote,
        content: str,
    ) -> ScratchpadCatalogCache:
        """Caches an individual lazily fetched Scratchpad note body."""
        return self._mutate_scratchpad_catalog(
            lambda cur: apply_scratchpad_body(cur, config_repo, note, content)
        )

    def delete_scratchpad_note_cache(
        self,
        config_repo: str,
        section: ScratchpadSection,
        filename: str,
    ) -> ScratchpadCatalogCache:
        """Removes a deleted note summary and cached body from Scratchpad Catalog Cache."""
        return self._mutate_scratchpad_catalog(
            lambda cur: apply_scratchpad_delete(cur, config_repo, section, filename)
        )


_DEFAULT_STORE: FactoryStateStore | None = None
_DEFAULT_STORE_LOCK = threading.Lock()


def get_default_store() -> FactoryStateStore:
    """Returns the shared process-level FactoryStateStore instance."""
    global _DEFAULT_STORE
    with _DEFAULT_STORE_LOCK:
        if _DEFAULT_STORE is None:
            _DEFAULT_STORE = FactoryStateStore()
        return _DEFAULT_STORE


def set_default_store(store: FactoryStateStore | None) -> None:
    """Overrides or resets the process-level FactoryStateStore instance."""
    global _DEFAULT_STORE
    with _DEFAULT_STORE_LOCK:
        _DEFAULT_STORE = store
