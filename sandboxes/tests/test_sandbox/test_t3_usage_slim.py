"""Tests for S3 slim Antigravity copies, age pruning, and volume migration (ADR 0156)."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import pytest

from scripts import t3_usage_harness, t3_usage_volume_migrate as migrate
from shared import t3_usage_slim
from shared.t3_usage_sync import T3UsageSync

QUERIES = {
    "gen_metadata": "SELECT rowid, idx, data FROM gen_metadata ORDER BY rowid",
    "steps": "SELECT rowid, idx, metadata FROM steps ORDER BY rowid",
    "trajectory_metadata_blob": "SELECT data FROM trajectory_metadata_blob",
}


def _seed_antigravity_db(
    path: Path, *, with_uncheckpointed_wal: bool = False, include_meta: bool = True
) -> sqlite3.Connection | None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    con.execute("CREATE TABLE gen_metadata(idx INTEGER PRIMARY KEY, data BLOB, size INTEGER)")
    con.execute("CREATE TABLE steps(idx INTEGER PRIMARY KEY, step_type INTEGER, metadata BLOB, step_payload BLOB)")
    con.execute("CREATE TABLE unused_extra(id INTEGER PRIMARY KEY, big BLOB)")
    con.execute("INSERT INTO gen_metadata(rowid, idx, data, size) VALUES (5, 0, X'0102', 99)")
    con.execute("INSERT INTO steps(rowid, idx, step_type, metadata, step_payload) VALUES (10, 0, 1, X'0304', ?)", (b"x" * 4096,))
    con.execute("INSERT INTO unused_extra(id, big) VALUES (1, ?)", (b"z" * 8192,))
    if include_meta:
        con.execute("CREATE TABLE trajectory_metadata_blob(id TEXT DEFAULT 'main', data BLOB)")
        con.execute("INSERT INTO trajectory_metadata_blob(rowid, id, data) VALUES (3, 'main', X'0506')")
    con.commit()
    if with_uncheckpointed_wal:
        con.execute("INSERT INTO steps(rowid, idx, step_type, metadata, step_payload) VALUES (11, 1, 1, X'0708', X'FFFF')")
        con.commit()
        return con
    con.close()
    return None


def _query_digest(con: sqlite3.Connection, table: str) -> tuple[int, str]:
    h = hashlib.sha256()
    rows = 0
    for row in con.execute(QUERIES[table]):
        h.update(repr(row).encode())
        rows += 1
    return rows, h.hexdigest()


class TestT3UsageSlimAndPrune(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.storage = self.root / "storage"
        self.userdata = self.root / "userdata"
        self.home = self.root / "home"
        self.storage.mkdir()
        self.userdata.mkdir()
        (self.storage / ".usage-layout").write_text("records-1\n", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_slim_preserves_uncheckpointed_wal_queries_and_mtime(self):
        src = self.home / ".gemini/antigravity-acp/conversations/conv-1.db"
        open_con = _seed_antigravity_db(src, with_uncheckpointed_wal=True, include_meta=True)
        try:
            target_mtime = 1_760_000_123.0
            os.utime(src, (target_mtime, target_mtime))
            os.utime(Path(f"{src}-wal"), (target_mtime + 10.0, target_mtime + 10.0))
            dst = self.storage / "conversations/conv-1.db"
            self.assertTrue(t3_usage_slim.slim_antigravity_db(src, dst))
            self.assertFalse(Path(f"{dst}-wal").exists())
            self.assertFalse(Path(f"{dst}-shm").exists())
            self.assertLess(abs(dst.stat().st_mtime - (target_mtime + 10.0)), 1e-3)

            with contextlib.closing(sqlite3.connect(dst)) as slim_con:
                self.assertEqual(slim_con.execute("PRAGMA journal_mode").fetchone()[0], "delete")
                tables = {r[0] for r in slim_con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertEqual(tables, {"gen_metadata", "steps", "trajectory_metadata_blob"})
                # `idx` is INTEGER PRIMARY KEY in this fixture, so each rowid is its idx. The uncheckpointed WAL row
                # (idx 1) is included. The fixture blobs are not valid protobuf, so the Usage Copy keeps no bytes of them.
                self.assertEqual(slim_con.execute(QUERIES["gen_metadata"]).fetchall(), [(0, 0, b"")])
                self.assertEqual(slim_con.execute(QUERIES["steps"]).fetchall(), [(0, 0, b""), (1, 1, b"")])
                self.assertEqual(slim_con.execute(QUERIES["trajectory_metadata_blob"]).fetchall(), [(b"",)])
                self.assertEqual(slim_con.execute("SELECT COUNT(*) FROM steps").fetchone()[0], 2)
        finally:
            if open_con:
                open_con.close()

    def test_slim_handles_missing_tables_corrupt_locked_and_wal_change_detection(self):
        conv_dir = self.home / ".gemini/antigravity-acp/conversations"
        valid = conv_dir / "partial.db"
        _seed_antigravity_db(valid, with_uncheckpointed_wal=False, include_meta=False)
        corrupt = conv_dir / "corrupt.db"
        corrupt.write_bytes(b"not a sqlite database")
        locked = conv_dir / "locked.db"
        _seed_antigravity_db(locked, with_uncheckpointed_wal=False, include_meta=True)

        syncer = T3UsageSync(self.storage, self.userdata, home_dir=self.home)
        lock_con = sqlite3.connect(locked)
        try:
            lock_con.execute("PRAGMA locking_mode=EXCLUSIVE")
            lock_con.execute("BEGIN EXCLUSIVE")
            lock_con.execute("INSERT INTO steps(rowid, idx, step_type, metadata, step_payload) VALUES (99, 9, 1, X'01', X'02')")
            # The production reader waits 1 s on a locked database. This lock never releases, so a 0.1 s busy
            # timeout takes the same "database is locked" path; testing.md allows the shortest real timeout.
            real_connect = sqlite3.connect

            def short_busy_connect(*args, **kwargs):
                return real_connect(*args, **{**kwargs, "timeout": 0.1})

            with patch.dict(os.environ, {"SANDBOX_NAME": "sb1"}), patch.object(
                sqlite3, "connect", side_effect=short_busy_connect
            ):
                first = syncer.sync()
                self.assertEqual(first["conversations"], 1)
                self.assertTrue((self.storage / "conversations/partial.db").is_file())
                second = syncer.sync()
                self.assertEqual(second["conversations"], 0)

                # Mutating WAL alone triggers re-slim even if main .db stat is untouched.
                with contextlib.closing(sqlite3.connect(valid)) as con:
                    con.execute("PRAGMA wal_autocheckpoint=0")
                    con.execute("INSERT INTO steps(rowid, idx, step_type, metadata, step_payload) VALUES (12, 2, 1, X'09', X'AA')")
                    con.commit()
                third = syncer.sync()
                self.assertEqual(third["conversations"], 1)
        finally:
            lock_con.rollback()
            lock_con.close()
        self.assertFalse((self.storage / "conversations/corrupt.db").exists())

    def test_slim_skips_empty_databases_without_used_tables(self):
        empty_src = self.home / ".gemini/antigravity-acp/conversations/empty.db"
        empty_src.parent.mkdir(parents=True, exist_ok=True)
        empty_src.write_bytes(b"")
        dst = self.storage / "conversations/empty.db"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"stale")
        self.assertFalse(t3_usage_slim.slim_antigravity_db(empty_src, dst))
        self.assertFalse(dst.exists())

        unrelated_src = self.home / ".gemini/antigravity-acp/conversations/unrelated.db"
        with contextlib.closing(sqlite3.connect(unrelated_src)) as con:
            con.execute("CREATE TABLE unrelated (x TEXT)")
        self.assertFalse(t3_usage_slim.slim_antigravity_db(unrelated_src, dst))
        self.assertFalse(dst.exists())

    def test_age_prune_respects_retention_boundaries_never_prune_and_daemon_schedule(self):
        now = 1_800_000_000.0
        for rel in ("cache", "cache/deltas", "conversations", "opencode"):
            (self.storage / rel).mkdir(parents=True, exist_ok=True)
        base = self.storage / "cache/usage-scan-cache-v17.json"
        rates = self.storage / "cache/usage-model-rates.json"
        marker = self.storage / ".usage-layout"
        old_conv = self.storage / "conversations/old.db"
        exact_conv = self.storage / "conversations/boundary.db"
        old_opencode = self.storage / "opencode/opencode-old.db"
        old_delta = self.storage / "cache/deltas/old.json"
        fresh_delta = self.storage / "cache/deltas/fresh.json"
        for p in (base, rates, marker, old_conv, exact_conv, old_opencode, old_delta, fresh_delta):
            if p != marker:
                p.write_text("x", encoding="utf-8")

        very_old = now - (200 * 86400)
        boundary = now - (92 * 86400)
        fresh = now - (10 * 86400)
        for p in (base, rates, marker, old_conv, old_opencode, old_delta):
            os.utime(p, (very_old, very_old))
        os.utime(exact_conv, (boundary, boundary))
        os.utime(fresh_delta, (fresh, fresh))

        # Unlimited retention removes nothing.
        (self.userdata / "settings.json").write_text(json.dumps({"usageHistoryRetentionDays": "unlimited"}))
        syncer = T3UsageSync(self.storage, self.userdata, home_dir=self.home)
        self.assertEqual(syncer.prune(now=now), 0)
        self.assertTrue(old_conv.is_file())

        # Default (absent settings.json) -> 92 days removes strictly older artifacts only.
        (self.userdata / "settings.json").unlink()
        self.assertEqual(syncer.prune(now=now), 3)
        self.assertFalse(old_conv.exists())
        self.assertFalse(old_opencode.exists())
        self.assertFalse(old_delta.exists())
        self.assertTrue(exact_conv.is_file())
        self.assertTrue(fresh_delta.is_file())
        self.assertTrue(base.is_file())
        self.assertTrue(rates.is_file())
        self.assertTrue(marker.is_file())

        # Unmarked legacy volume never prunes.
        marker.unlink()
        old_conv.write_text("x", encoding="utf-8")
        os.utime(old_conv, (very_old, very_old))
        self.assertEqual(syncer.prune(now=now), 0)
        self.assertTrue(old_conv.is_file())

    def test_daemon_prunes_at_start_and_daily_not_on_exit(self):
        syncer = T3UsageSync(self.storage, self.userdata, sync_interval=1, home_dir=self.home)
        events: list[str] = []
        monotonic_vals = iter([0.0, 1.0, 86401.0, 86401.0])

        def fake_sync():
            events.append("sync")
            if events.count("sync") >= 2:
                syncer._running = False
            return {"caches": 0, "conversations": 0, "transcripts": 0}

        with (
            patch.object(syncer, "hydrate", side_effect=lambda: events.append("hydrate") or {}),
            patch.object(syncer, "prune", side_effect=lambda: events.append("prune") or 0),
            patch.object(syncer, "sync", side_effect=fake_sync),
            patch("shared.t3_usage_sync.time.sleep"),
            patch("shared.t3_usage_sync.time.monotonic", side_effect=lambda: next(monotonic_vals)),
        ):
            syncer.run_daemon()
        self.assertEqual(events, ["hydrate", "prune", "sync", "prune", "sync", "sync"])


class TestT3UsageVolumeMigration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_build_idempotent_catchup_union_and_marker_written_last(self):
        src = self.root / "full"
        dst = self.root / "built"
        (src / "cache").mkdir(parents=True)
        (src / "claude/proj").mkdir(parents=True)
        (src / "codex/2026").mkdir(parents=True)
        (src / "claude/proj/c.jsonl").write_text("transcript", encoding="utf-8")
        (src / "codex/2026/x.jsonl").write_text("transcript", encoding="utf-8")
        (src / "cache/usage-model-rates.json").write_text("{\"rates\":1}", encoding="utf-8")
        (src / "cache/usage-scan-cache-v17.json").write_text(json.dumps({
            "version": 17, "models": ["m1"], "sessions": ["s1"],
            "sources": {"claude\0/root/.claude/projects": {"dir": "/root/.claude/projects", "volumeId": ""}},
            "files": {"/root/.claude/projects/a.jsonl": {
                "s": 10, "m": 100, "p": "claude", "r": [[100, 0, 0, 10, 0, 0, 5, 0, "k1", 0, 0]], "t": [], "mr": 0, "o": 10, "gl": 0, "gh": 0, "cs": None,
            }},
        }), encoding="utf-8")
        open_con = _seed_antigravity_db(src / "conversations/c1.db", with_uncheckpointed_wal=True, include_meta=True)
        try:
            (src / "opencode").mkdir(parents=True)
            with contextlib.closing(sqlite3.connect(src / "opencode/opencode.db")) as oc:
                oc.execute("PRAGMA journal_mode=WAL")
                oc.execute("CREATE TABLE item(id TEXT PRIMARY KEY)")
                oc.execute("INSERT INTO item VALUES ('legacy')")
                oc.commit()

            res1 = migrate.build_volume_dir(src, dst)
            self.assertGreater(res1["caches"], 0)
            self.assertEqual((dst / ".usage-layout").read_text(encoding="utf-8"), "records-1\n")
            self.assertFalse((dst / "claude").exists())
            self.assertFalse((dst / "codex").exists())
            self.assertTrue((dst / "opencode/opencode-legacy.db").is_file())
            self.assertTrue((dst / "conversations/c1.db").is_file())

            # Simulate concurrent sandbox data on target before a catch-up build run.
            (dst / "cache/deltas").mkdir(parents=True)
            (dst / "cache/deltas/sb-live.json").write_text("{\"version\":17}", encoding="utf-8")
            (dst / "opencode/opencode-sb-live.db").write_text("live-sb", encoding="utf-8")
            (src / "cache/usage-scan-cache-v17.json").write_text(json.dumps({
                "version": 17, "models": ["m2"], "sessions": ["s2"],
                "sources": {"claude\0/root/.claude/projects": {"dir": "/root/.claude/projects", "volumeId": ""}},
                "files": {"/root/.claude/projects/b.jsonl": {
                    "s": 10, "m": 200, "p": "claude", "r": [[200, 0, 0, 20, 0, 0, 8, 0, "k2", 0, 0]], "t": [], "mr": 0, "o": 10, "gl": 0, "gh": 0, "cs": None,
                }},
            }), encoding="utf-8")

            res2 = migrate.build_volume_dir(src, dst)
            self.assertEqual(res2["conversations"], 0)
            res3 = migrate.build_volume_dir(src, dst)
            self.assertEqual(res3["conversations"], 0)
        finally:
            if open_con:
                open_con.close()
        merged = json.loads((dst / "cache/usage-scan-cache-v17.json").read_text(encoding="utf-8"))
        self.assertEqual(set(merged["files"]), {"/root/.claude/projects/a.jsonl", "/root/.claude/projects/b.jsonl"})
        self.assertEqual((dst / "cache/deltas/sb-live.json").read_text(encoding="utf-8"), "{\"version\":17}")
        self.assertEqual((dst / "opencode/opencode-sb-live.db").read_text(encoding="utf-8"), "live-sb")

        # Interrupted build leaves no marker.
        incomplete = self.root / "incomplete"
        with patch.object(t3_usage_slim, "slim_antigravity_db", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                migrate.build_volume_dir(src, incomplete)
        self.assertFalse((incomplete / ".usage-layout").exists())

    def test_backup_modal_volume_read_only_mount(self):
        mock_src_vol, mock_dst_vol = MagicMock(), MagicMock()
        mock_src_vol.with_mount_options.return_value = "ro-src-mount"
        mock_sb = MagicMock()
        mock_sb.wait.return_value = None
        mock_sb.returncode = 0
        mock_sb.stdout.read.return_value = json.dumps({"files": 3, "bytes": 42, "verified": True})
        with (
            patch.object(migrate._volumes.modal.Volume, "from_name", side_effect=[mock_src_vol, mock_dst_vol]),
            patch.object(migrate._volumes.modal.App, "lookup", return_value="mock-app"),
            patch.object(migrate._volumes.modal.Image, "debian_slim", return_value="py-img"),
            patch.object(migrate._volumes.modal.Sandbox, "create", return_value=mock_sb) as mock_create,
        ):
            res = migrate.backup_modal_volume("t3code-usage-v1", "t3code-usage-v1-backup")
        self.assertEqual(res["verified"], True)
        mock_src_vol.with_mount_options.assert_called_once_with(read_only=True)
        self.assertEqual(mock_create.call_args.kwargs["volumes"], {"/src": "ro-src-mount", "/dst": mock_dst_vol})

        mock_fail = MagicMock()
        mock_fail.wait.return_value = None
        mock_fail.returncode = 2
        mock_fail.stdout.read.return_value = ""
        mock_fail.stderr.read.return_value = "boom"
        with (
            patch.object(migrate._volumes.modal.Volume, "from_name", side_effect=[MagicMock(), MagicMock()]),
            patch.object(migrate._volumes.modal.App, "lookup", return_value="mock-app"),
            patch.object(migrate._volumes.modal.Image, "debian_slim", return_value="py-img"),
            patch.object(migrate._volumes.modal.Sandbox, "create", return_value=mock_fail),
            self.assertRaisesRegex(RuntimeError, "rc=2"),
        ):
            migrate.backup_modal_volume("t3code-usage-v1", "t3code-usage-v1-backup")

    def test_verify_cli_maps_a_usage_difference_to_exit_one(self):
        """The real verifier proves a difference in the native test below; the regular run keeps the CLI's exit code."""
        with patch.object(migrate, "verify_volume_dirs", side_effect=migrate.UsageVerificationError("seeded")):
            self.assertEqual(migrate.main(["verify", str(self.root / "full-v"), str(self.root / "built-v")]), 1)

    @pytest.mark.native_t3
    @unittest.skipUnless(t3_usage_harness.T3_BINARY.is_file(), "T3 0.1.11 binary is not installed")
    def test_verify_matches_full_and_built_and_catches_seeded_difference(self):
        full_dir = self.root / "full-v"
        built_dir = self.root / "built-v"
        (full_dir / "cache").mkdir(parents=True)
        (full_dir / "claude/proj").mkdir(parents=True)
        (full_dir / "opencode").mkdir(parents=True)
        (full_dir / "claude/proj/c.jsonl").write_text(
            json.dumps({
                "type": "assistant", "timestamp": "2026-12-04T12:00:00.000Z", "sessionId": "sc", "requestId": "rc",
                "message": {"id": "mc", "model": "claude-sonnet-4-5", "usage": {"input_tokens": 50, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 10}},
            }) + "\n",
            encoding="utf-8",
        )
        with contextlib.closing(sqlite3.connect(full_dir / "opencode/opencode.db")) as oc:
            oc.execute("PRAGMA journal_mode=WAL")
            oc.execute("CREATE TABLE item(id TEXT PRIMARY KEY)")
            oc.execute("INSERT INTO item VALUES ('synthetic')")
            oc.commit()
        _seed_antigravity_db(full_dir / "conversations/conv-v.db", with_uncheckpointed_wal=True, include_meta=True)
        # Populate scan cache via T3 harness from full transcript so full_dir has a real T3 base cache.
        summary = t3_usage_harness.usage_totals(
            transcript_sources={".claude/projects": full_dir / "claude"},
            provider_roots={"/root/.claude": ("CLAUDE_CONFIG_DIR", ".claude")},
            export_cache_dir=full_dir / "cache",
        )
        self.assertTrue(summary["byProviderModelDay"])

        migrate.build_volume_dir(full_dir, built_dir)
        report = migrate.verify_volume_dirs(full_dir, built_dir)
        self.assertGreater(report["default"]["buckets"], 0)

        # Seed a difference in built_dir and confirm non-zero CLI exit + UsageVerificationError.
        cache_path = next((built_dir / "cache").glob("usage-scan-cache-*.json"))
        bad_cache = json.loads(cache_path.read_text(encoding="utf-8"))
        first_key = next(iter(bad_cache["files"]))
        bad_cache["files"][first_key]["r"][0][3] = 9999
        cache_path.write_text(json.dumps(bad_cache), encoding="utf-8")
        with self.assertRaises(migrate.UsageVerificationError):
            migrate.verify_volume_dirs(full_dir, built_dir)


if __name__ == "__main__":
    unittest.main()
