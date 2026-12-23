"""Tests for the marker-gated conflict-free T3 usage layout (ADR 0156 S1)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import pytest

from sandbox.launch_options._effects import LaunchEffects
from sandbox.launch_options._hooks import t3_persistence
from shared.t3_usage_layout import compact, sandbox_name
from shared.t3_usage_sync import T3UsageSync, main as sync_main

pytestmark = pytest.mark.slow_sandbox


def _t3_row(
    ts: int,
    model_idx: int,
    session_idx: int,
    tokens: int,
    dedupe: str,
    rate_model_idx: int | None = None,
) -> list:
    row = [ts, model_idx, session_idx, tokens, 0, 0, tokens, 0, dedupe, 0.01, 0]
    if rate_model_idx is not None:
        row.append(rate_model_idx)
    return row


def _t3_file_entry(mtime: int, provider: str, rows: list[list], tail_rows: list[list] | None = None) -> dict:
    return {
        "s": 128,
        "m": mtime,
        "p": provider,
        "r": rows,
        "t": tail_rows or [],
        "mr": 0,
        "o": 128,
        "gl": 0,
        "gh": 0,
        "cs": None,
    }


def _decode_records(cache: dict, path: str) -> list[tuple[str, str, str | None, str]]:
    """Simulate T3 Code's decodeScanCache index lookups for one file."""
    models = cache["models"]
    sessions = cache["sessions"]
    entry = cache["files"][path]
    return [
        (
            models[row[1]],
            sessions[row[2]],
            models[row[11]] if len(row) > 11 and row[11] is not None else None,
            row[8],
        )
        for row in [*entry["r"], *entry["t"]]
    ]


class TestT3UsageLayout(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.storage = self.root / "storage"
        self.cache = self.storage / "cache"
        self.cache.mkdir(parents=True)
        self.base = self.cache / "usage-scan-cache-v17.json"
        self.base.write_text(
            json.dumps(
                {
                    "version": 17,
                    "files": {},
                    "sources": {},
                    "models": [],
                    "sessions": [],
                    "coveredSince": {"claude\x00/root/.claude/projects": 1000},
                }
            ),
            encoding="utf-8",
        )
        (self.storage / ".usage-layout").write_text("records-1\n", encoding="utf-8")
        self.base_bytes = self.base.read_bytes()

    def tearDown(self):
        self.temp.cleanup()

    def syncer(self, label: str, storage: Path | None = None) -> T3UsageSync:
        return T3UsageSync(
            storage or self.storage,
            self.root / label / "userdata",
            home_dir=self.root / label / "home",
        )

    def test_two_sandboxes_merge_interned_cache_sources_and_opencode_files(self):
        snapshots = [self.root / "snapshot-one", self.root / "snapshot-two"]
        for snapshot in snapshots:
            shutil.copytree(self.storage, snapshot)
        sandboxes = [self.syncer("one", snapshots[0]), self.syncer("two", snapshots[1])]
        specs = [
            ("first", "/root/.claude/projects/a.jsonl", "claude-opus-5-5", "claude-opus-rate", "sess-a", "dk-a"),
            ("second", "/root/.codex/sessions/b.jsonl", "gpt-6-luna", "gpt-6-rate", "sess-b", "dk-b"),
        ]
        for syncer, (key, path, model, rate_model, sess, dedupe) in zip(sandboxes, specs):
            with patch.dict(os.environ, {"SANDBOX_NAME": key}):
                syncer.hydrate()
                cache_path = syncer.userdata_dir / "usage-scan-cache-v17.json"
                data = json.loads(cache_path.read_text())
                data["models"] = [model, rate_model]
                data["sessions"] = [sess]
                data["sources"] = {f"claude\x00{path}": {"dir": str(Path(path).parent), "volumeId": f"vol-{key}"}}
                data["files"][path] = _t3_file_entry(2000, "claude", [_t3_row(2000, 0, 0, 50, dedupe, 1)])
                cache_path.write_text(json.dumps(data))

                opencode = syncer.home_dir / ".local/share/opencode/opencode.db"
                opencode.parent.mkdir(parents=True, exist_ok=True)
                db = sqlite3.connect(opencode)
                try:
                    db.execute("PRAGMA journal_mode=WAL")
                    db.execute("PRAGMA wal_autocheckpoint=0")
                    db.execute("create table item (value text)")
                    db.execute("insert into item values (?)", (key,))
                    db.commit()
                    syncer.sync()
                finally:
                    db.close()

        # Simulate Modal v1 committing each sandbox's changed files to shared storage.
        for snapshot in snapshots:
            for folder in ("cache/deltas", "opencode"):
                for path in (snapshot / folder).glob("*"):
                    destination = self.storage / folder / path.name
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, destination)

        self.assertEqual(self.base.read_bytes(), self.base_bytes)
        deltas = list((self.cache / "deltas").glob("*.json"))
        self.assertEqual({p.name for p in deltas}, {"first.json", "second.json"})
        self.assertFalse((self.storage / "opencode" / "opencode.db").exists())
        persisted = list((self.storage / "opencode").glob("opencode-*"))
        self.assertEqual({p.name for p in persisted}, {"opencode-first.db", "opencode-second.db"})

        third = self.syncer("third")
        with patch.dict(os.environ, {"SANDBOX_NAME": "third"}):
            third.hydrate()
        merged = json.loads((third.userdata_dir / self.base.name).read_text())
        self.assertEqual(
            _decode_records(merged, "/root/.claude/projects/a.jsonl"),
            [("claude-opus-5-5", "sess-a", "claude-opus-rate", "dk-a")],
        )
        self.assertEqual(
            _decode_records(merged, "/root/.codex/sessions/b.jsonl"),
            [("gpt-6-luna", "sess-b", "gpt-6-rate", "dk-b")],
        )
        self.assertEqual(set(merged["sources"]), {"claude\x00/root/.claude/projects/a.jsonl", "claude\x00/root/.codex/sessions/b.jsonl"})
        self.assertIsInstance(merged["sources"], dict)
        # Opencode DBs were written as standalone consistent SQLite files without WAL/SHM.
        for db_file in persisted:
            with sqlite3.connect(db_file) as con:
                self.assertEqual(con.execute("PRAGMA journal_mode").fetchone()[0], "delete")
                # `item` is not a table the usage reader reads, so the Usage Copy keeps its schema and no rows.
                self.assertEqual(con.execute("SELECT COUNT(*) FROM item").fetchone()[0], 0)

    def test_name_sanitization_adds_hash_only_when_needed(self):
        self.assertEqual(sandbox_name({"SANDBOX_NAME": "clean-123", "APP_NAME": "fallback"}), "clean-123")
        self.assertEqual(sandbox_name({"APP_NAME": "app_1"}), "app_1")
        reduced = sandbox_name({"SANDBOX_NAME": "bad/name", "APP_NAME": "fallback"})
        self.assertRegex(reduced, r"^badname-[a-f0-9]{8}$")
        empty = sandbox_name({})
        self.assertRegex(empty, r"^sandbox-[a-f0-9]{8}$")

    def test_hydrate_merges_local_cache_and_later_name_wins_equal_mtime_tie(self):
        delta_dir = self.cache / "deltas"
        delta_dir.mkdir()
        payloads = {
            "a.json": {
                "version": 17,
                "models": ["model-a"],
                "sessions": ["sess-a"],
                "files": {"shared": _t3_file_entry(10, "claude", [_t3_row(10, 0, 0, 1, "a")])},
                "sources": {"k": {"dir": "/a", "volumeId": "v1"}},
            },
            "z.json": {
                "version": 17,
                "models": ["model-z"],
                "sessions": ["sess-z"],
                "files": {"shared": _t3_file_entry(10, "claude", [_t3_row(10, 0, 0, 2, "z")])},
                "sources": {"k": {"dir": "/z", "volumeId": "v2"}},
            },
        }
        tie = time.time_ns()
        for name, payload in payloads.items():
            path = delta_dir / name
            path.write_text(json.dumps(payload))
            os.utime(path, ns=(tie, tie))
        syncer = self.syncer("local")
        syncer.userdata_dir.mkdir(parents=True)
        (syncer.userdata_dir / self.base.name).write_text(
            json.dumps(
                {
                    "version": 17,
                    "models": ["model-local"],
                    "sessions": ["sess-local"],
                    "files": {"local": _t3_file_entry(11, "codex", [_t3_row(11, 0, 0, 3, "l")])},
                    "coveredSince": {"claude\x00/root/.claude/projects": 500},
                }
            )
        )
        syncer.hydrate()
        merged = json.loads((syncer.userdata_dir / self.base.name).read_text())
        self.assertEqual(_decode_records(merged, "shared"), [("model-z", "sess-z", None, "z")])
        self.assertEqual(_decode_records(merged, "local"), [("model-local", "sess-local", None, "l")])
        self.assertEqual(merged["coveredSince"], {"claude\x00/root/.claude/projects": 500})

    def test_same_name_relaunch_and_shifted_indices_exclude_other_sandbox_files(self):
        # Other sandbox already has a file in deltas; its intern indices will shift after our entries.
        delta_dir = self.cache / "deltas"
        delta_dir.mkdir()
        (delta_dir / "other.json").write_text(
            json.dumps(
                {
                    "version": 17,
                    "models": ["other-model"],
                    "sessions": ["other-sess"],
                    "sources": {"s-other": {"dir": "/o", "volumeId": "vo"}},
                    "files": {"/other.jsonl": _t3_file_entry(100, "claude", [_t3_row(100, 0, 0, 10, "o")])},
                }
            )
        )
        with patch.dict(os.environ, {"SANDBOX_NAME": "same"}):
            syncer = self.syncer("same")
            syncer.hydrate()
            local = syncer.userdata_dir / self.base.name
            data = json.loads(local.read_text())
            data["models"].append("my-model")
            data["sessions"].append("my-sess")
            my_idx_m = data["models"].index("my-model")
            my_idx_s = data["sessions"].index("my-sess")
            data["files"]["/kept.jsonl"] = _t3_file_entry(200, "claude", [_t3_row(200, my_idx_m, my_idx_s, 3, "k")])
            local.write_text(json.dumps(data))
            syncer.sync()

            # Foreign version delta is ignored at hydrate.
            (delta_dir / "foreign.json").write_text(json.dumps({"version": 16, "files": {"/old.jsonl": {}}}))
            relaunched = self.syncer("relaunch")
            relaunched.hydrate()
            re_local = json.loads((relaunched.userdata_dir / self.base.name).read_text())
            self.assertIn("/kept.jsonl", re_local["files"])
            # Force intern-table order reversal in local cache before syncing again.
            re_local["models"] = list(reversed(re_local["models"]))
            re_local["sessions"] = list(reversed(re_local["sessions"]))
            for p_entry in re_local["files"].values():
                for row in p_entry["r"]:
                    row[1] = len(re_local["models"]) - 1 - row[1]
                    row[2] = len(re_local["sessions"]) - 1 - row[2]
            (relaunched.userdata_dir / self.base.name).write_text(json.dumps(re_local))
            relaunched.sync()

            delta = json.loads((delta_dir / "same.json").read_text())
            self.assertEqual(set(delta["files"]), {"/kept.jsonl"})
            self.assertEqual(_decode_records(delta, "/kept.jsonl"), [("my-model", "my-sess", None, "k")])

            # Exit-trap process (separate CLI invocation) matches daemon sync result.
            (delta_dir / "same.json").unlink()
            code = sync_main(
                [
                    "--storage-dir",
                    str(self.storage),
                    "--userdata-dir",
                    str(relaunched.userdata_dir),
                    "--home-dir",
                    str(relaunched.home_dir),
                    "sync",
                ]
            )
            self.assertEqual(code, 0)
            trap_delta = json.loads((delta_dir / "same.json").read_text())
            self.assertEqual(trap_delta, delta)

            # T3 version upgrade writes the whole local cache as the delta.
            (relaunched.userdata_dir / "usage-scan-cache-v18.json").write_text(
                json.dumps({"version": 18, "models": ["m18"], "sessions": ["s18"], "sources": {}, "files": {"/k18.jsonl": _t3_file_entry(300, "claude", [_t3_row(300, 0, 0, 4, "k18")])}})
            )
            relaunched.sync()
        upgraded = json.loads((delta_dir / "same.json").read_text())
        self.assertEqual(upgraded["version"], 18)
        self.assertEqual(_decode_records(upgraded, "/k18.jsonl"), [("m18", "s18", None, "k18")])

    def test_missing_base_cache_merges_deltas_and_newer_local_survives_hydrate(self):
        self.base.unlink()
        delta_dir = self.cache / "deltas"
        delta_dir.mkdir()
        (delta_dir / "prior.json").write_text(
            json.dumps({"version": 17, "models": ["m1"], "sessions": ["s1"], "sources": {}, "files": {"/p.jsonl": _t3_file_entry(10, "claude", [_t3_row(10, 0, 0, 1, "p")])}})
        )
        s = self.syncer("nobase")
        with patch.dict(os.environ, {"SANDBOX_NAME": "nobase"}):
            s.hydrate()
            merged = json.loads((s.userdata_dir / "usage-scan-cache-v17.json").read_text())
            self.assertEqual(_decode_records(merged, "/p.jsonl"), [("m1", "s1", None, "p")])

            # Snapshot restore holding newer v18 cache is not overwritten and syncs v18 delta.
            (s.userdata_dir / "usage-scan-cache-v18.json").write_text(
                json.dumps({"version": 18, "models": ["m18"], "sessions": ["s18"], "sources": {}, "files": {"/n.jsonl": _t3_file_entry(20, "codex", [_t3_row(20, 0, 0, 2, "n")])}})
            )
            s.hydrate()
            s.sync()
        delta = json.loads((delta_dir / "nobase.json").read_text())
        self.assertEqual(delta["version"], 18)
        self.assertEqual(set(delta["files"]), {"/n.jsonl"})

    def test_marker_volume_syncs_usage_records_only(self):
        syncer = T3UsageSync(
            self.storage,
            self.root / "one/userdata",
            home_dir=self.root / "one/home",
        )
        claude_projects = syncer.home_dir / ".claude-profile/projects"
        # Payloads an earlier layout left on the volume stay in place: the sync neither
        # restores them nor copies any provider history back to the volume.
        legacy_files = {
            self.storage / "conversations" / "old.db": "antigravity",
            self.storage / "claude" / "proj" / "chat.jsonl": "claude",
            self.storage / "claude" / "proj" / "tool-results" / "tool.txt": "tool result",
            self.storage / "claude" / "memory" / "MEMORY.md": "memory",
            self.storage / "codex" / "session.jsonl": "codex",
            self.storage / "codex" / "session" / "tool-results" / "tool.txt": "tool result",
            self.storage / "codex" / "memory.md": "memory",
            self.storage / "opencode" / "opencode.db": "legacy opencode",
        }
        for path, content in legacy_files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

        with patch.dict(os.environ, {"SANDBOX_NAME": "one"}):
            hydrated = syncer.hydrate()
            self.assertFalse((syncer.home_dir / ".gemini/antigravity-acp/conversations").exists())
            self.assertFalse(claude_projects.exists())
            self.assertFalse((syncer.home_dir / ".codex/sessions").exists())
            self.assertFalse((syncer.home_dir / ".local/share/opencode").exists())

            live_antigravity = syncer.home_dir / ".gemini/antigravity-acp/conversations/live.db"
            live_antigravity.parent.mkdir(parents=True)
            with sqlite3.connect(live_antigravity) as db:
                db.execute("create table steps (idx integer, metadata blob, step_payload blob)")
                db.execute("create table unused_blob (data blob)")
                db.execute("insert into steps values (0, X'0102', ?)", (b"p" * 2048,))
                db.execute("insert into unused_blob values (?)", (b"u" * 4096,))
            live_claude = claude_projects / "proj" / "chat.jsonl"
            live_claude.parent.mkdir(parents=True)
            live_claude.write_text("live claude")
            (live_claude.parent / "tool-results").mkdir()
            (live_claude.parent / "tool-results/tool.txt").write_text("live tool result")
            (syncer.home_dir / ".claude-profile/memory").mkdir(parents=True)
            (syncer.home_dir / ".claude-profile/memory/MEMORY.md").write_text("live memory")
            live_codex = syncer.home_dir / ".codex-profile/sessions/session.jsonl"
            live_codex.parent.mkdir(parents=True)
            live_codex.write_text("live codex")
            (live_codex.parent / "tool-results").mkdir()
            (live_codex.parent / "tool-results/tool.txt").write_text("live tool result")
            (syncer.home_dir / ".codex-profile/memory").mkdir(parents=True)
            (syncer.home_dir / ".codex-profile/memory/MEMORY.md").write_text("live memory")
            live_opencode = syncer.home_dir / ".local/share/opencode/opencode.db"
            live_opencode.parent.mkdir(parents=True)
            with sqlite3.connect(live_opencode) as db:
                db.execute("create table item (value text)")
                db.execute("insert into item values ('live')")

            delta_dir = self.cache / "deltas"
            delta_dir.mkdir()
            (delta_dir / "other.json").write_text(
                json.dumps({"version": 17, "models": ["mx"], "sessions": ["sx"], "sources": {}, "files": {"/x.jsonl": _t3_file_entry(5, "claude", [_t3_row(5, 0, 0, 1, "x")])}})
            )
            synced = syncer.sync()
        self.assertEqual(hydrated, {"caches": 1, "conversations": 0, "transcripts": 0})
        self.assertEqual(synced["conversations"], 1)  # Antigravity flush slims SQLite on marker volumes (S3).
        self.assertEqual(synced["transcripts"], 1)  # OpenCode per-sandbox DB is counted here.
        with sqlite3.connect(self.storage / "conversations/live.db") as db:
            tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
            self.assertEqual(tables, {"steps"})
            # The fixture blob is not valid protobuf, so the Usage Copy keeps no bytes of it (ADR 0169 amendment).
            self.assertEqual(db.execute("select idx, metadata from steps").fetchall(), [(0, b"")])
        self.assertFalse((syncer.userdata_dir / "old.db").exists())
        self.assertEqual((claude_projects / "proj/chat.jsonl").read_text(), "live claude")
        self.assertFalse((syncer.home_dir / ".codex/sessions/session.jsonl").exists())
        self.assertEqual(live_codex.read_text(), "live codex")
        self.assertEqual((syncer.home_dir / ".claude-profile/memory/MEMORY.md").read_text(), "live memory")
        self.assertTrue((syncer.home_dir / ".local/share/opencode/opencode.db").is_file())
        with sqlite3.connect(live_opencode) as db:
            self.assertEqual(db.execute("select value from item").fetchone()[0], "live")
        for path in (self.storage / "claude").rglob("*"):
            if path.is_file():
                self.assertIn(path, legacy_files)
        for path in (self.storage / "codex").rglob("*"):
            if path.is_file():
                self.assertIn(path, legacy_files)
        self.assertTrue((self.storage / "opencode/opencode-one.db").is_file())
        marked_status = syncer.status()
        self.assertEqual(marked_status["persisted_conversations"], 2)
        self.assertEqual(marked_status["live_conversations"], 1)
        self.assertEqual(marked_status["persisted_cache_files"], 1)
        self.assertEqual(marked_status["live_cache_files"], 1)
        self.assertEqual(marked_status["deltas"], 1)  # The other sandbox's delta.
        self.assertEqual(marked_status["opencode_files"], 1)
        self.assertNotIn("persisted_transcripts", marked_status)
        for vol_dir in (self.storage / "claude", self.storage / "codex"):
            self.assertEqual({str(p.relative_to(vol_dir)) for p in vol_dir.rglob("*") if p.is_file()},
                             {str(p.relative_to(vol_dir)) for p in legacy_files if p.is_relative_to(vol_dir)})

        fresh = self.syncer("fresh")
        fresh.hydrate()
        content_before = json.loads((fresh.userdata_dir / self.base.name).read_text())
        self.assertEqual(compact(self.cache), 1)
        after = self.syncer("after")
        after.hydrate()
        self.assertEqual(json.loads((after.userdata_dir / self.base.name).read_text()), content_before)
        stat = after.status()
        self.assertEqual(stat["layout"], "records-1")
        self.assertEqual(stat["deltas"], 0)

        new_volume = self.root / "new-marker-volume"
        new_volume.mkdir()
        (new_volume / ".usage-layout").write_text("records-1\n", encoding="utf-8")
        new_sync = self.syncer("new-vol", new_volume)
        with patch.dict(os.environ, {"SANDBOX_NAME": "new-vol"}):
            new_sync.hydrate()
            new_sync.sync()
        self.assertFalse((new_volume / "claude").exists())
        self.assertFalse((new_volume / "codex").exists())

        (self.storage / ".usage-layout").unlink()
        (self.storage / "opencode/opencode-one.db").unlink()
        unmarked = self.syncer("unmarked")
        unmarked.hydrate()
        unmarked.sync()
        self.assertEqual(list((self.cache / "deltas").glob("*.json")), [])
        self.assertFalse(list((self.storage / "opencode").glob("opencode-*.db")))
        self.assertEqual(unmarked.status()["layout"], "none")

    @patch.dict(os.environ, {"OPENCODE_DATA_DIR": "/operator/opencode"})
    def test_opencode_data_dir_is_gated_by_marker_not_set_in_launch_hook(self):
        effects = LaunchEffects(active=frozenset())
        t3_persistence({"testing": False}, effects)
        self.assertIn("ANTIGRAVITY_DATA_DIR", effects.env)
        self.assertNotIn("OPENCODE_DATA_DIR", effects.env)
        script = (Path(__file__).resolve().parents[2] / "shared/startup.d/services/20-t3-server.sh").read_text()
        snippet_start = script.index('if [ "${ENABLE_T3_PERSISTENCE:-1}" = "1" ]')
        snippet_end = script.index('echo "🏝️  Starting T3 Code server', snippet_start)
        block = script[snippet_start:snippet_end]
        with tempfile.TemporaryDirectory() as tmp:
            storage = Path(tmp) / "storage"
            storage.mkdir()
            probe = (
                block.replace("/root/.t3-storage", str(storage))
                .replace("/etc/environment", f"{tmp}/env")
                .replace("/root/.bashrc", f"{tmp}/bashrc")
                .replace("/usr/local/bin/t3-usage-sync", "true")
            )
            env = {key: value for key, value in os.environ.items() if key not in ("OPENCODE_DATA_DIR", "T3_USAGE_URL")}
            env["T3_STORAGE_DIR"] = str(storage)
            env["T3_USERDATA_DIR"] = f"{tmp}/userdata"
            res_unmarked = subprocess.run(["bash", "-c", probe + 'printf "VAL=%s" "${OPENCODE_DATA_DIR:-}"'], capture_output=True, text=True, check=True, env=env)
            self.assertEqual(res_unmarked.stdout.splitlines()[-1], "VAL=")
            (storage / ".usage-layout").write_text("records-1\n")
            res_marked = subprocess.run(["bash", "-c", probe + 'printf "VAL=%s" "${OPENCODE_DATA_DIR:-}"'], capture_output=True, text=True, check=True, env=env)
            self.assertEqual(res_marked.stdout.splitlines()[-1], f"VAL=/root/.local/share/opencode,{storage}/opencode")


if __name__ == "__main__":
    unittest.main()
