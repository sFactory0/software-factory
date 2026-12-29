"""Tests for SQLite-backed FactoryStateStore persistence, WAL mode, atomicity, and backups."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

import pytest

from sandbox.apps import FactoryAppRecord, FactoryStateStore, LaunchRequestRecord

pytestmark = pytest.mark.slow_sandbox


class TestFactoryStateStore(unittest.TestCase):
    def test_saved_app_with_removed_t3_fields_still_loads(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            store.save_app(FactoryAppRecord(app_id="legacy", slug="legacy", title="Legacy"))
            legacy = {
                "app_id": "legacy", "slug": "legacy", "title": "Legacy",
                "t3": False, "no_t3_persist": True, "t3_usage_volume": "old-volume",
                "t3_port": 4100, "t3_ssh_host": "old-alias", "browser": False,
            }
            with store._tx() as conn:
                conn.execute("UPDATE apps SET data_json = ? WHERE app_id = ?", (json.dumps(legacy), "legacy"))

            loaded = store.get_app("legacy")
            self.assertEqual((loaded.t3, loaded.no_t3_persist, loaded.t3_usage_volume), (False, True, "old-volume"))
            self.assertEqual((loaded.t3_port, loaded.t3_ssh_host, loaded.browser), (4100, "old-alias", False))

    def test_app_and_launch_crud_roundtrip_and_sorting(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            app_old = FactoryAppRecord(
                app_id="app_old",
                slug="old-app",
                title="Old App",
                prompt="Build old app",
                created_at="2026-11-26T08:00:00+00:00",
                updated_at="2026-11-26T08:00:00+00:00",
            )
            app_new = FactoryAppRecord(
                app_id="app_new",
                slug="new-app",
                title="New App",
                prompt="Build new app",
                created_at="2026-11-26T09:00:00+00:00",
                updated_at="2026-11-26T09:00:00+00:00",
            )
            launch = LaunchRequestRecord(
                request_id="req_1",
                app_id="app_new",
                status="queued",
            )

            store.save_app(app_old)
            store.create_app_and_launch(app_new, launch)

            listed = store.list_apps()
            self.assertEqual([item.app_id for item in listed], ["app_new", "app_old"])
            self.assertEqual(store.get_app("app_new").slug, "new-app")
            self.assertEqual(store.get_launch("req_1").status, "queued")

            updated = store.update_launch("req_1", status="ready")
            self.assertEqual(updated.status, "ready")
            self.assertEqual(store.get_launch("req_1").status, "ready")

            self.assertTrue(store.delete_app("app_new"))
            self.assertIsNone(store.get_app("app_new"))
            self.assertIsNone(store.get_launch("req_1"))
            self.assertTrue(store.delete_app("app_old"))
            self.assertFalse(store.delete_app("app_missing"))

    def test_sqlite_wal_mode_unique_slug_and_atomic_rollback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            self.assertEqual(store.db_path, Path(tmpdir) / "factory.db")

            with sqlite3.connect(store.db_path) as conn:
                mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
                tables = {
                    row[0]
                    for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
            self.assertEqual(mode.lower(), "wal")
            self.assertTrue(
                {
                    "apps",
                    "launches",
                    "sandbox_features",
                    "singletons",
                }
                <= tables
            )

            app = FactoryAppRecord(app_id="app_1", slug="shared-slug", title="First", prompt="One")
            store.save_app(app)

            # Unique slug constraint rejects colliding distinct app_ids.
            dup = FactoryAppRecord(app_id="app_2", slug="shared-slug", title="Second", prompt="Two")
            with self.assertRaises(sqlite3.IntegrityError):
                store.save_app(dup)

            # A commit failure during create_app_and_launch rolls back both inserts atomically.
            orig_before_commit = store._before_commit
            store._before_commit = lambda: (_ for _ in ()).throw(RuntimeError("disk full"))
            try:
                with self.assertRaises(RuntimeError):
                    store.create_app_and_launch(
                        FactoryAppRecord(app_id="app_atomic", slug="atomic-slug", title="Atomic", prompt="A"),
                        LaunchRequestRecord(request_id="req_atomic", app_id="app_atomic"),
                    )
            finally:
                store._before_commit = orig_before_commit
            self.assertIsNone(store.get_app("app_atomic"))
            self.assertIsNone(store.get_launch("req_atomic"))

    def test_a_launch_saved_with_a_pairing_token_loads_without_keeping_it(self):
        row = {"request_id": "req_old", "app_id": "app_old", "status": "ready",
               "handoff_url": "https://t3/env/thr#token=stale", "handoff_expires_at": "2026-01-01T00:00:00+00:00"}
        loaded = LaunchRequestRecord.model_validate(row)
        self.assertEqual(loaded.status, "ready")
        self.assertNotIn("handoff_url", loaded.model_dump())
        self.assertNotIn("token=", loaded.model_dump_json())

    def test_a_database_from_before_prime_sandboxes_were_retired_opens_without_them(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "factory.db"
            with sqlite3.connect(db_path) as conn:
                conn.executescript(
                    "CREATE TABLE apps (app_id TEXT PRIMARY KEY, slug TEXT NOT NULL UNIQUE, status TEXT NOT NULL,"
                    " testing INTEGER NOT NULL DEFAULT 0, sandbox_id TEXT, prime_key TEXT, latest_request_id TEXT,"
                    " dev_port INTEGER, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, data_json TEXT NOT NULL);"
                    "CREATE TABLE primes (prime_key TEXT PRIMARY KEY, status TEXT NOT NULL, sandbox_id TEXT,"
                    " owner_request_id TEXT, updated_at TEXT NOT NULL, data_json TEXT NOT NULL);"
                )
                old_app = FactoryAppRecord(app_id="app_old", slug="old", title="Old", prompt="Old")
                payload = json.loads(old_app.model_dump_json())
                payload["prime_key"] = "default__vm-1__mob-0"
                conn.execute(
                    "INSERT INTO apps (app_id, slug, status, prime_key, created_at, updated_at, data_json)"
                    " VALUES ('app_old', 'old', 'ready', 'default__vm-1__mob-0', ?, ?, ?)",
                    (old_app.created_at, old_app.updated_at, json.dumps(payload)),
                )

            store = FactoryStateStore(db_path=db_path)

            with sqlite3.connect(db_path) as conn:
                tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                columns = {row[1] for row in conn.execute("PRAGMA table_info(apps)")}
            self.assertNotIn("primes", tables)
            self.assertNotIn("prime_key", columns)
            self.assertEqual(store.get_app("app_old").title, "Old")
            store.save_app(store.get_app("app_old"))

    def test_import_json_directory_idempotency_and_online_backup_restore(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            legacy = root / "legacy-json"
            for sub in ("apps", "launches", "issue-drafts", "codex", "codex-attempts", "claude", "claude-attempts"):
                (legacy / sub).mkdir(parents=True)
            app = FactoryAppRecord(app_id="app_mig", slug="mig", title="Mig", prompt="Mig", testing=True)
            launch = LaunchRequestRecord(request_id="req_mig", app_id="app_mig", status="ready")
            (legacy / "apps" / "app_mig.json").write_text(app.model_dump_json(), encoding="utf-8")
            (legacy / "launches" / "req_mig.json").write_text(launch.model_dump_json(), encoding="utf-8")
            (legacy / "github-repos.json").write_text(json.dumps({"org": "o", "repos": []}), encoding="utf-8")
            # Retired Issue Draft files are not read or parsed by the legacy import.
            (legacy / "issue-drafts" / "retired.json").write_text("{not json", encoding="utf-8")

            store = FactoryStateStore(db_path=root / "db" / "factory.db")
            first = store.import_json_directory(legacy)
            self.assertEqual(set(first), {"apps", "launches", "singletons"})
            self.assertEqual(first["apps"], 1)
            self.assertEqual(first["launches"], 1)
            self.assertEqual(first["singletons"], 1)
            self.assertTrue(store.get_app("app_mig").testing)

            # Second import is idempotent and does not overwrite newer state.
            store.update_app("app_mig", status="ready")
            second = store.import_json_directory(legacy)
            self.assertEqual(second["apps"], 0)
            self.assertEqual(store.get_app("app_mig").status, "ready")

            backup_file = root / "backups" / "factory.db.bak"
            store.backup_to(backup_file)
            self.assertTrue(backup_file.is_file())
            store.delete_app("app_mig")
            self.assertIsNone(store.get_app("app_mig"))

            store.restore_from(backup_file)
            restored = store.get_app("app_mig")
            self.assertIsNotNone(restored)
            self.assertEqual(restored.status, "ready")

    def test_concurrent_updates_across_distinct_keys_and_shared_store_lock(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store_a = FactoryStateStore(root_dir=Path(tmpdir))
            store_b = FactoryStateStore(root_dir=Path(tmpdir))
            self.assertIs(store_a._lock, store_b._lock)

            for idx in range(6):
                store_a.create_app_and_launch(
                    FactoryAppRecord(app_id=f"app_{idx}", slug=f"app-{idx}", title=f"App {idx}", prompt="P"),
                    LaunchRequestRecord(request_id=f"req_{idx}", app_id=f"app_{idx}"),
                )

            def _update(idx: int) -> None:
                target = store_a if idx % 2 == 0 else store_b
                target.update_app(f"app_{idx}", status="ready", sandbox_id=f"sb-{idx}")
                target.update_launch(f"req_{idx}", status="ready")

            with ThreadPoolExecutor(max_workers=6) as pool:
                list(pool.map(_update, range(6)))

            apps = {a.app_id: a for a in store_a.list_apps()}
            self.assertEqual(len(apps), 6)
            for idx in range(6):
                self.assertEqual(apps[f"app_{idx}"].status, "ready")
                self.assertEqual(store_b.get_launch(f"req_{idx}").status, "ready")

    def test_update_app_if_current_request_prevents_stale_clobber(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            store.save_app(
                FactoryAppRecord(
                    app_id="app_race",
                    slug="race",
                    title="Race",
                    prompt="Race",
                    latest_request_id="req_new",
                )
            )
            self.assertIsNone(store.update_app_if_current_request("app_race", "req_old", status="ready"))
            self.assertEqual(store.get_app("app_race").status, "provisioning")
            updated = store.update_app_if_current_request("app_race", "req_new", status="ready")
            self.assertIsNotNone(updated)
            self.assertEqual(updated.status, "ready")
            self.assertIsNone(store.update_app_if_current_request("app_missing", "req_new", status="ready"))

    def test_rejects_unsafe_record_ids(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            self.assertIsNone(store.get_app("../etc/passwd"))
            with self.assertRaises(ValueError):
                store.save_app(
                    FactoryAppRecord(
                        app_id="../escape",
                        slug="escape",
                        title="Escape",
                        prompt="Escape",
                    )
                )
