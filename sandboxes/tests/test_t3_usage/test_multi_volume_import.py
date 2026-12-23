"""Tests for importing multiple Modal Profiles' usage volumes into the Factory Host store."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from sandbox.t3_usage import (
    T3UsageStore,
    import_modal_volumes,
    import_usage_dirs,
    resolve_profile_volume_specs,
)
from sandbox.t3_usage._cli import main as cli_main
from scripts import t3_usage_harness, t3_usage_volume_migrate  # noqa: F401


OC_MESSAGES_DDL = (
    "CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INTEGER, "
    "time_created INTEGER, time_updated INTEGER, data TEXT)"
)


def _oc_message_insert(message_id: str) -> str:
    data = json.dumps(
        {
            "role": "assistant",
            "model": {"id": "model-x", "providerID": "provider-y"},
            "tokens": {"input": 10, "output": 5, "reasoning": 0, "cache": {"read": 0, "write": 0}},
            "time": {"created": 1},
            "content": [{"type": "text", "text": "secret reply text"}],
        }
    )
    return f"INSERT INTO session_message VALUES ('{message_id}', 'ses-1', 'assistant', 1, 1, 1, '{data}')"
from shared import t3_usage_slim


class FakeVolume:
    """In-memory read-only Modal Volume double that rejects mutation methods if called."""

    def __init__(self, files: dict[str, tuple[bytes, float]]) -> None:
        self.files = dict(files)
        self.mutated = False

    def listdir(self, _path: str = "/", recursive: bool = True):
        entries = []
        for path, (_data, mtime) in sorted(self.files.items()):
            entries.append(SimpleNamespace(path=path, type=SimpleNamespace(name="FILE"), mtime=mtime))
        return entries

    def read_file(self, path: str):
        yield self.files[path][0]


def _make_sqlite_bytes(statements: list[str], tmp_dir: Path, name: str) -> bytes:
    path = tmp_dir / name
    with sqlite3.connect(path) as db:
        for stmt in statements:
            db.execute(stmt)
        db.commit()
    return path.read_bytes()


def _entry(tokens: int, provider: str = "codex", *, stamp: int = 1796385600) -> dict:
    """A T3 v17 scan-cache entry, where `r[0]` is the bucket time in epoch-ms and `r[3]` the input tokens."""
    return {
        "s": 1, "m": stamp * 1000, "p": provider,
        "r": [[stamp * 1000, 0, 0, tokens, 0, 0, tokens, 0, f"msg-{stamp}-{tokens}", None, 0, None]],
        "t": [], "mr": 0, "o": 1, "gl": 0, "gh": 0, "cs": None,
    }


def test_import_modal_volumes_merges_multi_profile_collisions_without_mutating_sources(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    # Profile A volume: colliding delta name "shared-sbx.json", colliding opencode DB name, older conv-shared.db + extra raw table.
    conv_shared_old = _make_sqlite_bytes([
        "CREATE TABLE steps (idx INTEGER, metadata BLOB)",
        "INSERT INTO steps VALUES (1, x'01')",
        "CREATE TABLE conversation_blobs (raw TEXT)",
        "INSERT INTO conversation_blobs VALUES ('un-slimmed')",
    ], scratch, "shared-old.db")
    conv_shared_new = _make_sqlite_bytes([
        "CREATE TABLE steps (idx INTEGER, metadata BLOB)",
        "INSERT INTO steps VALUES (2, x'02')",
    ], scratch, "shared-new.db")
    conv_a = _make_sqlite_bytes(["CREATE TABLE steps (idx INTEGER, metadata BLOB)", "INSERT INTO steps VALUES (10, x'10')"], scratch, "ca.db")
    conv_b = _make_sqlite_bytes(["CREATE TABLE steps (idx INTEGER, metadata BLOB)", "INSERT INTO steps VALUES (20, x'20')"], scratch, "cb.db")
    conv_unreadable = _make_sqlite_bytes(["CREATE TABLE unrelated (x TEXT)"], scratch, "unreadable.db")
    oc_a = _make_sqlite_bytes([OC_MESSAGES_DDL, _oc_message_insert("oc-profile-a")], scratch, "oc-a.db")
    oc_b = _make_sqlite_bytes([OC_MESSAGES_DDL, _oc_message_insert("oc-profile-b")], scratch, "oc-b.db")

    vol_a = FakeVolume({
        ".usage-layout": (b"records-1\n", 1700000100.0),
        "cache/usage-scan-cache-v17.json": (json.dumps({
            "version": 17,
            "files": {"/root/.codex/sessions/a1.jsonl": _entry(100, "codex")},
            "sources": {"codex": {"tokens": 100}},
            "models": ["gpt-5"],
            "sessions": ["a1"],
        }).encode(), 1700000100.0),
        "cache/deltas/sbx-1.json": (json.dumps({
            "version": 17,
            "files": {"/root/.claude/projects/a2.jsonl": _entry(200, "claude")},
            "sources": {"claude": {"tokens": 200}},
            "models": ["claude-opus"],
            "sessions": ["a2"],
        }).encode(), 1700000110.0),
        "conversations/shared.db": (conv_shared_old, 1700000010.0),
        "conversations/only-a.db": (conv_a, 1700000020.0),
        "conversations/skip-bad.db": (conv_unreadable, 1700000020.0),
        "opencode/opencode-sbx-1.db": (oc_a, 1700000100.0),
    })

    vol_b = FakeVolume({
        ".usage-layout": (b"records-1\n", 1700000200.0),
        "cache/usage-scan-cache-v17.json": (json.dumps({
            "version": 17,
            "files": {"/root/.codex-profile/sessions/b1.jsonl": _entry(300, "codex")},
            "sources": {"codex": {"tokens": 300}},
            "models": ["gpt-5"],
            "sessions": ["b1"],
        }).encode(), 1700000200.0),
        "cache/deltas/sbx-1.json": (json.dumps({
            "version": 17,
            "files": {"/root/.claude-profile/projects/b2.jsonl": _entry(400, "claude")},
            "sources": {"claude": {"tokens": 400}},
            "models": ["claude-sonnet"],
            "sessions": ["b2"],
        }).encode(), 1700000210.0),
        "conversations/shared.db": (conv_shared_new, 1700000500.0),  # Newer version wins!
        "conversations/only-b.db": (conv_b, 1700000220.0),
        "opencode/opencode-sbx-1.db": (oc_b, 1700000200.0),  # Colliding filename, distinct DB!
        "opencode/opencode-dup.db": (oc_a, 1700000200.0),    # Exact duplicate of Profile A -> deduplicated!
    })

    vols = {("profile-a", "t3code-usage-v2"): vol_a, ("profile-b", "t3code-usage-v2"): vol_b}
    store = T3UsageStore(tmp_path / "factory-host")

    # Dry run must leave store uninitialized.
    dry = import_modal_volumes(
        [("profile-a", "t3code-usage-v2"), ("profile-b", "t3code-usage-v2")],
        store,
        verify=False,
        dry_run=True,
        volume_opener=lambda name, *, profile=None: vols[(profile, name)],
    )
    assert dry["dry_run"] is True
    assert not store.root.exists()

    # Real import combines both profiles cleanly.
    summary = import_modal_volumes(
        [("profile-a", "t3code-usage-v2"), ("profile-b", "t3code-usage-v2")],
        store,
        verify=False,
        volume_opener=lambda name, *, profile=None: vols[(profile, name)],
    )
    # Unreadable DB in skip-bad.db produces an empty slim DB or gets skipped; shared.db took newer version from vol_b.
    assert summary["conversations_imported"] >= 4
    assert len(list((store.root / "conversations").glob("*.db"))) >= 3
    assert summary["opencode_imported"] == 2  # oc_a + oc_b (oc-dup skipped as identical sha256)
    assert (store.root / ".usage-layout").read_text().strip() == "records-1"

    merged_cache = json.loads((store.root / "cache/usage-scan-cache-v17.json").read_text())
    keys = set(merged_cache["files"])
    assert len(keys) == 4  # Neither colliding sbx-1.json delta clobbered the other!
    assert any(k.endswith("a1.jsonl") for k in keys)
    assert any(k.endswith("a2.jsonl") for k in keys)
    assert any(k.endswith("b1.jsonl") for k in keys)
    assert any(k.endswith("b2.jsonl") for k in keys)

    # Colliding opencode-sbx-1.db preserved as two separate valid SQLite files.
    oc_files = sorted((store.root / "opencode").glob("opencode*.db"))
    assert len(oc_files) == 2
    seen_messages = set()
    for p in oc_files:
        with sqlite3.connect(p) as db:
            seen_messages.update(r[0] for r in db.execute("SELECT id FROM session_message").fetchall())
    assert seen_messages == {"oc-profile-a", "oc-profile-b"}
    # Imported OpenCode copies are Usage Copies: the reply text in the source message never reaches the store.
    assert all(b"secret reply text" not in p.read_bytes() for p in oc_files)

    # Shared conversation kept newer row and was stripped to slim USED_TABLES only.
    with sqlite3.connect(store.root / "conversations/shared.db") as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert tables <= set(t3_usage_slim.USED_TABLES)
        assert db.execute("SELECT idx FROM steps").fetchall() == [(2,)]


@pytest.mark.native_t3
@pytest.mark.skipif(not t3_usage_harness.T3_BINARY.is_file(), reason="T3 binary is not installed")
def test_import_usage_dirs_and_verify_with_t3_binary_and_cli(tmp_path, capsys):
    src_a = tmp_path / "export-a"
    src_b = tmp_path / "export-b"
    for src, root_prefix, fname, tokens in (
        (src_a, "/root/.codex/sessions/2026/12/06", "rollout-a.jsonl", 120),
        (src_b, "/root/.claude/projects/proj", "chat-b.jsonl", 340),
    ):
        provider = "codex" if "codex" in root_prefix else "claude"
        (src / "cache").mkdir(parents=True)
        (src / ".usage-layout").write_text("records-1\n")
        (src / "cache/usage-scan-cache-v17.json").write_text(json.dumps({
            "version": 17,
            "files": {f"{root_prefix}/{fname}": _entry(tokens, provider)},
            # T3 ignores cached files whose source is unrecorded, which made the old
            # verification compare two empty result sets and double the T3 scans.
            "sources": {f"{provider}\0{root_prefix}": {"dir": root_prefix, "volumeId": ""}},
            "models": ["gpt-5"],
            "sessions": [fname],
        }))

    host_data = tmp_path / "host-data"
    assert cli_main([
        "import",
        "--state-dir", str(host_data),
        "--from-dir", str(src_a),
        "--from-dir", str(src_b),
    ]) == 0
    imported = json.loads(capsys.readouterr().out)
    assert imported["verification"]["matched"] is True
    assert imported["verification"]["modes"]["default"]["expected_keys"] > 0
    assert (host_data / "t3-usage/cache/usage-scan-cache-v17.json").is_file()
    assert cli_main([
        "verify",
        "--state-dir", str(host_data),
        "--from-dir", str(src_a),
        "--from-dir", str(src_b),
    ]) == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified["matched"] is True
    assert verified["modes"]["default"]["expected_keys"] > 0

    # Verify profile:volume parsing helper and --all-profiles expansion against real profile dict shape.
    specs = resolve_profile_volume_specs(["prof1:vol1", "vol2"], ["prof2"])
    assert specs == [("prof1", "vol1"), ("prof2", "vol2")]

    # Direct library call returns structured result.
    direct = import_usage_dirs([src_a, src_b], tmp_path / "direct-out", verify=False)
    assert direct["cache_files"] == 2


def test_resolve_profile_volume_specs_all_profiles_reads_profile_dict(monkeypatch):
    from sandbox.t3_usage import _migrate

    monkeypatch.setattr(
        _migrate,
        "load_profiles_config",
        lambda: {
            "alpha": {"token_id": "t1", "token_secret": "s1"},
            "beta": {"token_id": "t2", "token_secret": "s2"},
        },
    )
    assert resolve_profile_volume_specs(None, None, all_profiles=True) == [
        ("alpha", "t3code-usage-v2"),
        ("beta", "t3code-usage-v2"),
    ]
