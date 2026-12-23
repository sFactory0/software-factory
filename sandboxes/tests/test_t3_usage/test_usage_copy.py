"""Usage Copy contract: what a sandbox may send, what the Factory Host accepts, and what restores keep (ADR 0169).

Expected values are written out by hand from the protobuf field numbers and message keys the T3 Code usage
reader reads, never by calling the module under test.
"""

from __future__ import annotations

import calendar
import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tarfile
import time
from urllib.request import urlopen as real_urlopen

import pytest

from sandbox.t3_usage import T3UsageReportService, T3UsageStore
from sandbox.t3_usage._archive import discard_staged, stage_archive
from scripts import t3_usage_harness
from shared import t3_usage_copy as usage_copy
from shared import t3_usage_slim
from shared.image import T3_VERSION
from shared.t3_usage_sync import T3UsageSync

T3_BINARY = Path("/opt/t3/t3")
DAY_MS = calendar.timegm((2026, 12, 6, 12, 0, 0)) * 1000
PROSE = b"the user asked about the parser"


def _varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _num(field: int, value: int) -> bytes:
    return _varint(field << 3) + _varint(value)


def _msg(field: int, payload: bytes) -> bytes:
    return _varint((field << 3) | 2) + _varint(len(payload)) + payload


def _gen_entry(text_extra: bool) -> bytes:
    """One Antigravity generation the reader prices; text_extra adds prose the reader never reads."""
    timestamp = _msg(4, _num(1, DAY_MS // 1000) + _num(2, 0))
    usage = _num(2, 1000) + _num(5, 200) + _msg(7, b"req-7") + _msg(11, b"req-11") + _msg(12, b"req-12")
    generation = _num(3, 1525) + _msg(9, timestamp) + _msg(19, b"gemini-4-hydrogen") + _msg(4, usage)
    if text_extra:
        generation += _msg(2, PROSE) + _msg(8, PROSE) + _msg(4, _msg(13, PROSE) + _num(10, 100))
    return _msg(1, generation)


def _sqlite(path: Path, statements: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(path)) as con:
        for statement in statements:
            con.execute(statement)
        con.commit()
    return path


def _opencode_full(path: Path) -> Path:
    """A full OpenCode database: assistant reply text, a user prompt, a session title and a message part."""
    assistant = json.dumps(
        {
            "model": {"id": "deepseek", "providerID": "opencode-go"},
            "tokens": {"input": 1000, "output": 100, "reasoning": 20, "cache": {"read": 200, "write": 0}},
            "cost": 0,
            "time": {"created": DAY_MS},
            "finish": "stop",
            "content": [{"type": "text", "text": "secret reply"}],
        }
    )
    user = json.dumps({"time": {"created": DAY_MS}, "text": "secret prompt"})
    return _sqlite(
        path,
        [
            "PRAGMA user_version = 7",
            "CREATE TABLE session_v2 (id TEXT PRIMARY KEY, parent_id TEXT, fork_session_id TEXT, "
            "fork_boundary TEXT, title TEXT NOT NULL, directory TEXT NOT NULL, cost REAL NOT NULL, "
            "doorbell INTEGER NOT NULL, time_created INTEGER NOT NULL, time_updated INTEGER NOT NULL)",
            "INSERT INTO session_v2 VALUES ('ses-1', NULL, NULL, NULL, 'secret title', '/home/x/project', 1.5, 0, "
            f"{DAY_MS}, {DAY_MS})",
            "INSERT INTO session_v2 VALUES ('ses-2', 'ses-1', 'ses-1', "
            "'{\"type\":\"through\",\"messageID\":\"m-1\"}', 'fork', '/home/x', 0, 0, "
            f"{DAY_MS}, {DAY_MS})",
            "CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INTEGER, "
            "time_created INTEGER, time_updated INTEGER, data TEXT NOT NULL)",
            "CREATE UNIQUE INDEX session_message_session_seq_idx ON session_message (session_id, seq)",
            f"INSERT INTO session_message VALUES ('m-1', 'ses-1', 'assistant', 1, {DAY_MS}, {DAY_MS}, '{assistant}')",
            f"INSERT INTO session_message VALUES ('m-2', 'ses-1', 'user', 2, {DAY_MS}, {DAY_MS}, '{user}')",
            "CREATE TABLE session_part (message_id TEXT, session_id TEXT, ordinal INTEGER, type TEXT, data TEXT)",
            "INSERT INTO session_part VALUES ('m-1', 'ses-1', 0, 'text', '{\"text\":\"secret part\"}')",
            "CREATE TABLE kv (key TEXT, value TEXT)",
            "INSERT INTO kv VALUES ('k', 'secret kv value')",
        ],
    )


def _antigravity_full(path: Path, *, text_extra: bool) -> Path:
    return _sqlite(
        path,
        [
            "CREATE TABLE gen_metadata (idx INTEGER, data BLOB)",
            f"INSERT INTO gen_metadata(rowid, idx, data) VALUES (5, 0, X'{_gen_entry(text_extra).hex()}')",
            "CREATE TABLE steps (idx INTEGER, metadata BLOB, step_payload BLOB)",
            "INSERT INTO steps(rowid, idx, metadata, step_payload) VALUES (10, 0, X'', X'0102')",
            "CREATE TABLE trajectory_metadata_blob (data BLOB)",
            "INSERT INTO trajectory_metadata_blob(rowid, data) VALUES (3, X'')",
        ],
    )


def _rows(path: Path, query: str) -> list[tuple]:
    with contextlib.closing(sqlite3.connect(path)) as con:
        return con.execute(query).fetchall()


# --- Antigravity protobuf -----------------------------------------------------------------------------


def test_filter_keeps_listed_fields_at_each_depth_in_order_and_drops_the_rest():
    blob = _msg(1, _num(3, 7) + _msg(2, b"prompt") + _msg(4, _num(1, 9) + _msg(6, b"other"))) + _msg(2, b"top") + _num(5, 1)
    spec = {1: {3: None, 4: {1: None}}, 5: None}

    expected = _msg(1, _num(3, 7) + _msg(4, _num(1, 9))) + _num(5, 1)

    assert usage_copy.filter_fields(blob, spec) == expected


def test_generation_keeps_only_reader_fields_and_the_dedupe_identifiers_verbatim():
    expected = _msg(
        1,
        _num(3, 1525)
        + _msg(9, _msg(4, _num(1, DAY_MS // 1000) + _num(2, 0)))
        + _msg(19, b"gemini-4-hydrogen")
        + _msg(4, _num(2, 1000) + _num(5, 200) + _msg(7, b"req-7") + _msg(11, b"req-11") + _msg(12, b"req-12"))
        + _msg(4, _num(10, 100)),
    )

    redacted = usage_copy.redact_blob("gen_metadata", _gen_entry(text_extra=True))

    assert redacted == expected
    assert PROSE not in redacted


@pytest.mark.parametrize("blob", [b"\x01\x02", b"\x0a\x05abc", b"\x0b", b"\x00"])
def test_unparseable_blob_becomes_empty_and_never_keeps_raw_bytes(blob):
    assert usage_copy.redact_blob("gen_metadata", blob) == b""
    assert usage_copy.redact_blob("trajectory_metadata_blob", blob) == b""


def test_unreadable_nested_message_is_dropped_rather_than_kept_raw():
    # Field 4 is a usage message, but its payload is not valid protobuf; the whole field goes.
    blob = _msg(1, _num(3, 5) + _msg(4, b"\x0a\xff"))
    assert usage_copy.redact_blob("gen_metadata", blob) == _msg(1, _num(3, 5))


# --- OpenCode messages and database copies ------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (
            {
                "role": "assistant",
                "model": {"id": "m", "providerID": "p"},
                "tokens": {"input": 1, "output": 2, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                "cost": 3,
                "time": {"created": 4},
                "content": [{"type": "text", "text": "secret"}],
                "snapshot": {"hash": "abc"},
                "finish": "stop",
                "error": {"message": "secret error"},
            },
            {"role": "assistant", "model": {"id": "m", "providerID": "p"}, "tokens": {"input": 1, "output": 2, "reasoning": 0, "cache": {"read": 0, "write": 0}}, "cost": 3, "time": {"created": 4}},
        ),
        ({"time": {"created": 5}, "text": "secret prompt"}, {"time": {"created": 5}}),
        ({"modelID": "legacy", "providerID": "p", "tokens": {"input": 9}, "text": "x"}, {"modelID": "legacy", "providerID": "p", "tokens": {"input": 9}}),
    ],
)
def test_message_json_keeps_only_the_keys_the_usage_reader_parses(data, expected):
    assert json.loads(usage_copy.redact_message(json.dumps(data))) == expected


@pytest.mark.parametrize("data", ["not json", "[1, 2]", None])
def test_message_that_is_not_an_object_becomes_an_empty_object(data):
    assert usage_copy.redact_message(data) == "{}"


def test_opencode_copy_keeps_row_identity_fork_links_and_drops_text(tmp_path):
    source = _opencode_full(tmp_path / "full.db")
    copy = tmp_path / "copy.db"

    written = usage_copy.redact_opencode_db(source, copy)

    assert written == 2
    assert b"secret" not in copy.read_bytes()
    assert _rows(copy, "SELECT rowid, id, session_id, type, seq FROM session_message ORDER BY rowid") == [
        (1, "m-1", "ses-1", "assistant", 1),
        (2, "m-2", "ses-1", "user", 2),
    ]
    keys = [sorted(json.loads(data)) for (data,) in _rows(copy, "SELECT data FROM session_message ORDER BY rowid")]
    assert keys == [["cost", "model", "time", "tokens"], ["time"]]
    assert _rows(copy, "SELECT id, parent_id, fork_session_id, fork_boundary, title, directory, cost, doorbell FROM session_v2 ORDER BY id") == [
        ("ses-1", None, None, None, "", "", 0, 0),
        ("ses-2", "ses-1", "ses-1", '{"type":"through","messageID":"m-1"}', "", "", 0, 0),
    ]
    assert _rows(copy, "SELECT COUNT(*) FROM session_part") == [(0,)]
    assert _rows(copy, "SELECT COUNT(*) FROM kv") == [(0,)]
    assert _rows(copy, "PRAGMA user_version") == [(7,)]
    assert usage_copy.opencode_copy_violations(copy) == []
    assert usage_copy.opencode_copy_violations(source)


def test_usage_copy_is_a_fixed_point_of_its_own_redaction(tmp_path):
    copy = tmp_path / "copy.db"
    usage_copy.redact_opencode_db(_opencode_full(tmp_path / "full.db"), copy)
    again = tmp_path / "again.db"

    usage_copy.redact_opencode_db(copy, again)

    assert _rows(again, "SELECT * FROM session_message ORDER BY rowid") == _rows(copy, "SELECT * FROM session_message ORDER BY rowid")
    assert usage_copy.opencode_copy_violations(again) == []


def test_antigravity_copy_keeps_rowids_and_reader_fields_and_is_clean(tmp_path):
    full = _antigravity_full(tmp_path / "full.db", text_extra=True)
    copy = tmp_path / "copy.db"

    assert t3_usage_slim.slim_antigravity_db(full, copy)

    assert PROSE not in copy.read_bytes()
    assert _rows(copy, "SELECT rowid, idx FROM gen_metadata") == [(5, 0)]
    assert _rows(copy, "SELECT rowid, idx FROM steps") == [(10, 0)]
    assert usage_copy.antigravity_copy_violations(copy) == []
    assert usage_copy.antigravity_copy_violations(full)


# --- The Factory Host accepts only Usage Copies -------------------------------------------------------


def test_host_refuses_a_full_opencode_copy_and_stores_nothing(tmp_path):
    store = T3UsageStore(tmp_path / "host")
    full = _opencode_full(tmp_path / "full.db").read_bytes()

    with pytest.raises(ValueError, match="not a T3 usage copy"):
        store.put_writer_file("writer-1", "opencode/opencode-writer-1.db", full)

    assert not (store.root / "opencode" / "opencode-writer-1.db").exists()


def test_host_accepts_a_usage_copy_and_refuses_text_in_a_conversation_copy(tmp_path):
    store = T3UsageStore(tmp_path / "host")
    copy = tmp_path / "copy.db"
    usage_copy.redact_opencode_db(_opencode_full(tmp_path / "full.db"), copy)
    accepted = store.put_writer_file("writer-1", "opencode/opencode-writer-1.db", copy.read_bytes())
    assert accepted["updated"] is True

    conv_full = _antigravity_full(tmp_path / "conv-full.db", text_extra=True).read_bytes()
    with pytest.raises(ValueError, match="not a T3 usage copy"):
        store.put_writer_file("writer-1", "conversations/conv.db", conv_full)


# --- Restores and imports keep usage only --------------------------------------------------------------


def test_restore_of_an_archive_made_before_the_format_keeps_usage_and_drops_text(tmp_path):
    archive = tmp_path / "legacy.tar.gz"
    members = {
        "opencode/opencode-writer-1.db": _opencode_full(tmp_path / "oc.db").read_bytes(),
        "conversations/conv.db": _antigravity_full(tmp_path / "cv.db", text_extra=True).read_bytes(),
        "cache/deltas/writer-1.json": b'{"version": 18, "files": {}, "models": [], "sessions": []}',
    }
    with tarfile.open(archive, "w:gz") as tar:
        for name, payload in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            info.mtime = int(time.time())
            tar.addfile(info, io.BytesIO(payload))

    staged = stage_archive(tmp_path / "state", archive)
    try:
        staged_oc = staged.path / "opencode/opencode-writer-1.db"
        staged_cv = staged.path / "conversations/conv.db"
        assert staged_oc.is_file() and staged_cv.is_file()
        assert b"secret" not in staged_oc.read_bytes()
        assert PROSE not in staged_cv.read_bytes()
        assert usage_copy.opencode_copy_violations(staged_oc) == []
        assert usage_copy.antigravity_copy_violations(staged_cv) == []
        assert (staged.path / "cache/deltas/writer-1.json").is_file()
    finally:
        discard_staged(staged.path)


# --- Local storage and producers ----------------------------------------------------------------------


def test_normalize_rewrites_stored_full_copies_once_and_trusts_recorded_copies(tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    userdata = tmp_path / "userdata"
    (storage / ".usage-layout").parent.mkdir(parents=True)
    (storage / ".usage-layout").write_text("records-1\n", encoding="utf-8")
    _opencode_full(storage / "opencode" / "opencode-pulled.db")
    _antigravity_full(storage / "conversations" / "pulled.db", text_extra=True)
    recorded = storage / "conversations" / "recorded.db"
    assert t3_usage_slim.slim_antigravity_db(_antigravity_full(tmp_path / "live.db", text_extra=True), recorded)
    usage_copy.record_clean(userdata, "conversations/recorded.db", recorded)

    checked: list[Path] = []
    real = usage_copy.copy_violations
    monkeypatch.setattr(usage_copy, "copy_violations", lambda kind, path: (checked.append(path), real(kind, path))[1])
    assert t3_usage_slim.normalize_storage(storage, userdata) == 2
    assert recorded not in checked
    for path in (storage / "opencode" / "opencode-pulled.db", storage / "conversations" / "pulled.db", recorded):
        assert usage_copy.copy_violations("opencode" if "opencode" in path.parts else "conversation", path) == []
        assert b"secret" not in path.read_bytes() and PROSE not in path.read_bytes()

    checked.clear()
    assert t3_usage_slim.normalize_storage(storage, userdata) == 0
    assert checked == []


def test_normalize_keeps_an_unreadable_stored_copy_for_a_later_sync(tmp_path):
    storage = tmp_path / "storage"
    userdata = tmp_path / "userdata"
    (storage / "conversations").mkdir(parents=True)
    torn = storage / "conversations" / "torn.db"
    torn.write_bytes(b"SQLite format 3\x00 truncated mid-write")

    assert t3_usage_slim.normalize_storage(storage, userdata) == 0

    assert torn.read_bytes().startswith(b"SQLite format 3")
    assert "conversations/torn.db" not in usage_copy.read_clean_state(userdata)


def test_sync_writes_usage_copies_of_live_opencode_and_antigravity_databases(tmp_path):
    home = tmp_path / "home"
    storage = tmp_path / "storage"
    userdata = tmp_path / "userdata"
    storage.mkdir()
    (storage / ".usage-layout").write_text("records-1\n", encoding="utf-8")
    _opencode_full(home / ".local/share/opencode/opencode.db")
    _antigravity_full(home / ".gemini/antigravity-acp/conversations/conv-1.db", text_extra=True)

    counts = T3UsageSync(storage, userdata, home_dir=home, writer_id="writer-1").sync()

    assert counts["conversations"] == 1 and counts["transcripts"] == 1
    oc_copy = storage / "opencode/opencode-writer-1.db"
    cv_copy = storage / "conversations/conv-1.db"
    assert usage_copy.opencode_copy_violations(oc_copy) == []
    assert usage_copy.antigravity_copy_violations(cv_copy) == []
    assert b"secret" not in oc_copy.read_bytes() and PROSE not in cv_copy.read_bytes()


def test_usage_copy_format_is_pinned_to_the_sandbox_t3_release():
    assert usage_copy.READER_T3_VERSION == T3_VERSION


# --- Real T3 reader ----------------------------------------------------------------------------------


@pytest.mark.native_t3
@pytest.mark.skipif(not T3_BINARY.is_file(), reason=f"{T3_BINARY} is not installed")
def test_real_t3_report_is_unchanged_by_usage_copies(tmp_path, monkeypatch):
    full = T3UsageStore(tmp_path / "full")
    full.ensure_initialized()
    _opencode_full(full.root / "opencode" / "opencode-sbx.db")
    _antigravity_full(full.root / "conversations" / "conv.db", text_extra=True)
    copy = T3UsageStore(tmp_path / "copy")
    copy.ensure_initialized()
    usage_copy.redact_opencode_db(full.root / "opencode" / "opencode-sbx.db", copy.root / "opencode" / "opencode-sbx.db")
    t3_usage_slim.slim_antigravity_db(full.root / "conversations" / "conv.db", copy.root / "conversations" / "conv.db")
    # The default suite blocks operator HTTP; this test starts a local T3 server.
    monkeypatch.setattr(t3_usage_harness, "urlopen", real_urlopen, raising=False)

    full_buckets = T3UsageReportService(full, cache_path=tmp_path / "full-report.json").refresh(time_zone="UTC")["buckets"]
    copy_buckets = T3UsageReportService(copy, cache_path=tmp_path / "copy-report.json").refresh(time_zone="UTC")["buckets"]

    assert {b["provider"] for b in full_buckets} == {"opencode", "antigravity"}
    assert sum(b["records"] for b in full_buckets) == 2
    assert copy_buckets == full_buckets
    assert os.path.exists(tmp_path / "copy-report.json")
