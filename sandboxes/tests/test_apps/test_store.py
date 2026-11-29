"""Tests for SQLite-backed FactoryStateStore persistence, WAL mode, atomicity, and backups."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from sandbox.apps import FactoryAppRecord, FactoryStateStore, LaunchRequestRecord
from sandbox.apps._models import PrimeSandboxRecord


class TestFactoryStateStore(unittest.TestCase):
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

            future_expiry = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
            updated = store.update_launch(
                "req_1",
                status="ready",
                handoff_url="https://t3/env/thr#token=abc",
                handoff_expires_at=future_expiry,
            )
            self.assertEqual(updated.status, "ready")
            self.assertEqual(store.get_launch("req_1").handoff_url, "https://t3/env/thr#token=abc")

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
                {"apps", "launches", "primes", "issue_drafts", "codex_records", "codex_attempts", "singletons"}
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

    def test_expired_handoff_url_is_scrubbed_on_read_without_rewriting_row(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            app = FactoryAppRecord(app_id="app_exp", slug="exp", title="Exp", prompt="Exp")
            past = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
            launch = LaunchRequestRecord(
                request_id="req_exp",
                app_id="app_exp",
                status="ready",
                handoff_url="https://t3/env/thr#token=stale",
                handoff_expires_at=past,
            )
            _, saved_launch = store.create_app_and_launch(app, launch)

            fetched = store.get_launch("req_exp")
            self.assertIsNotNone(fetched)
            self.assertIsNone(fetched.handoff_url)
            self.assertEqual(fetched.updated_at, saved_launch.updated_at)

            reopened = FactoryStateStore(db_path=store.db_path)
            apps, primes = reopened.list_apps_and_primes()
            self.assertEqual(len(apps), 1)
            self.assertEqual(primes, [])

    def test_import_json_directory_idempotency_and_online_backup_restore(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            legacy = root / "legacy-json"
            for sub in ("apps", "launches", "primes", "issue-drafts", "codex", "codex-attempts"):
                (legacy / sub).mkdir(parents=True)
            app = FactoryAppRecord(app_id="app_mig", slug="mig", title="Mig", prompt="Mig", testing=True)
            launch = LaunchRequestRecord(request_id="req_mig", app_id="app_mig", status="ready")
            prime = PrimeSandboxRecord(prime_key="pk_1", status="ready", sandbox_id="sb-1")
            (legacy / "apps" / "app_mig.json").write_text(app.model_dump_json(), encoding="utf-8")
            (legacy / "launches" / "req_mig.json").write_text(launch.model_dump_json(), encoding="utf-8")
            (legacy / "primes" / "pk_1.json").write_text(prime.model_dump_json(), encoding="utf-8")
            (legacy / "github-repos.json").write_text(json.dumps({"org": "o", "repos": []}), encoding="utf-8")

            store = FactoryStateStore(db_path=root / "db" / "factory.db")
            first = store.import_json_directory(legacy)
            self.assertEqual(first["apps"], 1)
            self.assertEqual(first["launches"], 1)
            self.assertEqual(first["primes"], 1)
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
