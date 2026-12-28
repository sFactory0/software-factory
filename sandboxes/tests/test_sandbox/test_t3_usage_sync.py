"""Unit tests for the T3 Code usage synchronizer (ADR 0156): the layout-marker guard and the records-1 behaviour."""

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import urllib.parse

from shared.t3_usage_sync import ACK_FILE, T3UsageSync, main
import pytest

pytestmark = pytest.mark.slow_sandbox

CACHE = "usage-scan-cache-v17.json"
ENTRY = {"s": 1, "m": 1, "p": "claude", "r": [[1, 0, 0, 1, 0, 0, 1, 0, "d", 0.1, 0]], "t": [], "mr": 0, "o": 1,
         "gl": 0, "gh": 0, "cs": None}
DOC = {"version": 17, "files": {"/root/.claude/projects/a.jsonl": ENTRY}, "sources": {}, "models": ["m"], "sessions": ["s"]}
REMOTE_URL = "https://factory.test/api/t3-usage"
# Usage Copy schemas with no rows: a conversation copy keeps the usage tables, an OpenCode copy keeps no text.
CONVERSATION_COPY = ("create table gen_metadata (idx integer, data blob); create table steps (idx integer, metadata blob); "
                     "create table trajectory_metadata_blob (data blob);")
OPENCODE_COPY = "create table item (value text);"


def _tree(root: Path) -> dict[str, int]:
    return {str(p.relative_to(root)): (p.stat().st_size if p.is_file() else -1) for p in sorted(root.rglob("*"))}


def _files(root: Path) -> dict[str, bytes]:
    """Every regular file under root by relative path, so a test can show that nothing was removed or rewritten."""
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _usage_copy(path: Path, schema: str) -> bytes:
    """Writes a stored Usage Copy from its schema and returns its bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    try:
        db.executescript(schema)
    finally:
        db.close()
    return path.read_bytes()


class FakeHost:
    """A scripted Factory Host: the manifest answers with a fixed body, every upload succeeds, and each upload is logged."""

    def __init__(self, manifest: bytes) -> None:
        self.manifest = manifest
        self.uploads: list[str] = []

    def __call__(self, request, timeout):
        if request.get_method() == "PUT":
            self.uploads.append(urllib.parse.unquote(request.full_url.split("/files/", 1)[1]))
            return 200, {}, b"{}"
        return 200, {}, self.manifest


class TestT3UsageSync(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.storage = self.root / "storage"
        self.userdata = self.root / "userdata"
        self.home = self.root / "home"
        env_patch = patch.dict("os.environ", {"SANDBOX_NAME": "sb-test"})
        env_patch.start()
        self.addCleanup(env_patch.stop)
        for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
            os.environ.pop(name, None)

    def tearDown(self):
        self.temp_dir.cleanup()

    def syncer(self) -> T3UsageSync:
        return T3UsageSync(storage_dir=self.storage, userdata_dir=self.userdata, home_dir=self.home)

    def volume(self, *, marked: bool) -> None:
        """A volume holding what an earlier layout left behind, with or without the layout marker."""
        for relative, text in {
            "cache/usage-scan-cache-v17.json": json.dumps(DOC),
            "conversations/old.db": "antigravity",
            "claude/proj/chat.jsonl": "claude transcript",
            "codex/session.jsonl": "codex transcript",
            "opencode/opencode.db": "legacy opencode",
        }.items():
            path = self.storage / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        if marked:
            (self.storage / ".usage-layout").write_text("records-1\n")

    def test_a_missing_volume_is_skipped(self):
        syncer = self.syncer()
        zeros = {"caches": 0, "conversations": 0, "transcripts": 0}
        self.assertEqual(syncer.hydrate(), zeros)
        self.assertEqual(syncer.sync(), zeros)
        self.assertFalse(self.userdata.exists())

    def test_a_volume_without_the_marker_is_never_written_to(self):
        self.volume(marked=False)
        before = _tree(self.storage)
        syncer = self.syncer()
        (self.userdata).mkdir()
        (self.userdata / CACHE).write_text(json.dumps(DOC))
        transcript = self.home / ".claude/projects/p/s.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.write_text("live transcript")
        with self.assertLogs("t3-usage-sync", level="WARNING") as logged:
            for _ in range(3):
                syncer.hydrate()
                syncer.sync()
        self.assertEqual(_tree(self.storage), before)
        self.assertEqual([p.name for p in self.userdata.iterdir()], [CACHE])
        self.assertEqual(sum("layout marker" in line for line in logged.output), 1)  # said once, not every cycle
        self.assertEqual(syncer.status()["layout"], "none")

    def test_a_marker_volume_hydrates_the_usage_cache_and_nothing_else(self):
        self.volume(marked=True)
        before = _tree(self.storage)
        counts = self.syncer().hydrate()
        self.assertEqual(counts, {"caches": 1, "conversations": 0, "transcripts": 0})
        self.assertEqual(sorted(p.name for p in self.userdata.iterdir() if p.name.startswith("usage-scan-cache")), [CACHE])
        self.assertFalse((self.home / ".gemini").exists())
        self.assertFalse((self.home / ".claude").exists())
        self.assertFalse((self.home / ".codex").exists())
        self.assertEqual(_tree(self.storage), before)

    def test_a_marker_volume_receives_usage_records_and_no_history(self):
        self.volume(marked=True)
        self.userdata.mkdir()
        (self.userdata / CACHE).write_text(json.dumps({**DOC, "files": {"/root/.claude/projects/new.jsonl": ENTRY}}))
        (self.home / ".claude/projects/p").mkdir(parents=True)
        (self.home / ".claude/projects/p/s.jsonl").write_text("live claude")
        (self.home / ".codex/sessions").mkdir(parents=True)
        (self.home / ".codex/sessions/r.jsonl").write_text("live codex")
        live = self.home / ".local/share/opencode/opencode.db"
        live.parent.mkdir(parents=True)
        with sqlite3.connect(live) as db:
            db.execute("create table item (value text)")
        counts = self.syncer().sync()
        self.assertEqual(counts["caches"], 1)
        self.assertEqual(counts["transcripts"], 1)  # the per-sandbox OpenCode database
        self.assertEqual(json.loads((self.storage / "cache/deltas/sb-test.json").read_text())["files"].keys(),
                         {"/root/.claude/projects/new.jsonl"})
        self.assertTrue((self.storage / "opencode/opencode-sb-test.db").is_file())
        for live in ("s.jsonl", "r.jsonl"):  # the sandbox's own transcripts never reach the volume
            self.assertFalse(list(self.storage.rglob(live)))
        self.assertEqual((self.storage / "claude/proj/chat.jsonl").read_text(), "claude transcript")  # left as found

    def test_status_reports_accurate_counts(self):
        syncer = self.syncer()
        initial = syncer.status()
        self.assertFalse(initial["storage_mounted"])
        self.assertEqual((initial["persisted_conversations"], initial["persisted_cache_files"]), (0, 0))
        self.volume(marked=True)
        updated = syncer.status()
        self.assertTrue(updated["storage_mounted"])
        self.assertEqual(updated["layout"], "records-1")
        self.assertEqual((updated["persisted_conversations"], updated["persisted_cache_files"]), (1, 1))

    def test_cli_subcommands_run_on_marked_and_unmarked_volumes(self):
        for marked in (True, False):
            with self.subTest(marked=marked):
                self.volume(marked=marked)
                for action in ("status", "hydrate", "sync", "compact"):
                    code = main([
                        "--storage-dir", str(self.storage), "--userdata-dir", str(self.userdata),
                        "--home-dir", str(self.home), action,
                    ])
                    self.assertEqual(code, 0)
                (self.storage / ".usage-layout").unlink(missing_ok=True)

    def remote(self, root: Path, host: FakeHost) -> T3UsageSync:
        """A syncer for the scripted Factory Host, with its writer pinned to sb-test."""
        return T3UsageSync(
            storage_dir=root / "storage", userdata_dir=root / "userdata", home_dir=root / "home",
            usage_url=REMOTE_URL, usage_token="synthetic-token", writer_id="sb-test", http_opener=host,
        )

    def seed(self, root: Path, acknowledged: tuple[str, ...] = ()) -> dict[str, bytes]:
        """A marked volume holding each kind of file the empty-manifest prune meets; acknowledged names hold their copy's hash."""
        storage = root / "storage"
        written: dict[str, bytes] = {}
        for rel, text in (
            ("cache/usage-scan-cache-v17.json", json.dumps(DOC)),  # a base cache the host omits
            ("cache/deltas/sb-test.json", json.dumps(DOC)),  # this sandbox's own delta
            ("cache/deltas/peer.json", json.dumps(DOC)),  # another sandbox's delta
            ("cache/usage-model-rates.json", "{}"),
        ):
            (storage / rel).parent.mkdir(parents=True, exist_ok=True)
            (storage / rel).write_text(text)
            written[rel] = (storage / rel).read_bytes()
        for rel, schema in (
            ("conversations/acme.db", CONVERSATION_COPY),
            ("conversations/beta.db", CONVERSATION_COPY),
            ("opencode/opencode-peer.db", OPENCODE_COPY),
            ("opencode/opencode.db", OPENCODE_COPY),
        ):
            written[rel] = _usage_copy(storage / rel, schema)
        (storage / ".usage-layout").write_text("records-1\n")
        (root / "userdata").mkdir(parents=True, exist_ok=True)
        (root / "userdata" / ACK_FILE).write_text(json.dumps({rel: _sha256(written[rel]) for rel in acknowledged}))
        return written

    def test_an_empty_manifest_keeps_every_usage_copy_the_host_omits(self):
        written = self.seed(self.root, acknowledged=("conversations/acme.db", "opencode/opencode-peer.db"))
        self.remote(self.root, FakeHost(b'{"files": []}')).hydrate()
        for rel in ("conversations/acme.db", "conversations/beta.db", "opencode/opencode-peer.db",
                    "opencode/opencode.db", "cache/deltas/sb-test.json"):
            with self.subTest(rel=rel):
                self.assertEqual((self.storage / rel).read_bytes(), written[rel])
        self.assertEqual(json.loads((self.userdata / ACK_FILE).read_text()), {
            "conversations/acme.db": _sha256(written["conversations/acme.db"]),
            "opencode/opencode-peer.db": _sha256(written["opencode/opencode-peer.db"]),
        })

    def test_an_empty_manifest_still_removes_the_cache_files_it_omits(self):
        for rates_acknowledged in (False, True):
            with self.subTest(rates_acknowledged=rates_acknowledged):
                root = self.root / f"rates-{rates_acknowledged}"
                self.seed(root, acknowledged=("cache/usage-model-rates.json",) if rates_acknowledged else ())
                self.remote(root, FakeHost(b'{"files": []}')).hydrate()
                storage = root / "storage"
                self.assertFalse((storage / "cache/usage-scan-cache-v17.json").exists())
                self.assertFalse((storage / "cache/deltas/peer.json").exists())
                self.assertTrue((storage / "cache/deltas/sb-test.json").is_file())
                self.assertEqual((storage / "cache/usage-model-rates.json").exists(), not rates_acknowledged)

    def test_an_acknowledged_copy_is_not_uploaded_again_after_the_manifest_omits_it(self):
        self.seed(self.root)
        host = FakeHost(b'{"files": []}')
        syncer = self.remote(self.root, host)
        syncer.sync()  # the host receives the copy and acknowledges it
        self.assertEqual(host.uploads.count("conversations/acme.db"), 1)
        syncer.hydrate()  # the host's manifest now omits the copy
        syncer.sync()
        self.assertTrue((self.storage / "conversations/acme.db").is_file())
        self.assertEqual(host.uploads.count("conversations/acme.db"), 1)

    def test_a_manifest_without_a_files_list_is_refused_and_prunes_nothing(self):
        for body in (b"{}", b"[]", b"null", b'{"files": {}}'):
            with self.subTest(body=body.decode()):
                root = self.root / body.hex()
                self.seed(root, acknowledged=("conversations/acme.db", "opencode/opencode-peer.db"))
                before = _files(root / "storage")
                with self.assertLogs("t3-usage-sync", level="WARNING") as logged:
                    self.remote(root, FakeHost(body)).hydrate()
                self.assertEqual(_files(root / "storage"), before)
                self.assertEqual(sum("Could not fetch T3 usage manifest" in line for line in logged.output), 1)


if __name__ == "__main__":
    unittest.main()
