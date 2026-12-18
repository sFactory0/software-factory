"""Regression checks for every Provider counted by the cached T3 usage report (ADR 0171)."""

from __future__ import annotations

import contextlib
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from urllib.request import urlopen as real_urlopen

import pytest

from sandbox.providers import with_automation
from sandbox.t3_usage import T3UsageReportService, T3UsageStore
from scripts import t3_usage_harness

T3_BINARY = Path("/opt/t3/t3")
NOON_MS = int(datetime(2026, 12, 6, 12, tzinfo=timezone.utc).timestamp() * 1000)


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        out.append(byte | 0x80 if value else byte)
        if not value:
            return bytes(out)


def _proto_varint(field: int, value: int) -> bytes:
    return _varint(field << 3) + _varint(value)


def _proto_bytes(field: int, payload: bytes) -> bytes:
    return _varint((field << 3) | 2) + _varint(len(payload)) + payload


def _antigravity_gen_metadata() -> bytes:
    """A minimal gen_metadata entry T3 Code 0.1.15 decodes as one priced Gemini generation."""
    seconds = NOON_MS // 1000
    timestamp = _proto_bytes(4, _proto_varint(1, seconds) + _proto_varint(2, 0))
    usage = (
        _proto_varint(2, 1000)
        + _proto_varint(4, 0)
        + _proto_varint(5, 200)
        + _proto_varint(9, 20)
        + _proto_varint(10, 100)
    )
    generation = (
        _proto_varint(3, 1525)
        + _proto_bytes(9, timestamp)
        + _proto_bytes(19, b"gemini-4-hydrogen")
        + _proto_bytes(4, usage)
    )
    return _proto_bytes(1, generation)


def _write_provider_databases(store: T3UsageStore) -> None:
    store.ensure_initialized()
    message = {
        "role": "assistant",
        "model": {"id": "deepseek-v4.1-flash", "providerID": "opencode-go"},
        "tokens": {"input": 1000, "output": 100, "reasoning": 20, "cache": {"read": 200, "write": 0}},
        "time": {"created": NOON_MS},
    }
    with contextlib.closing(sqlite3.connect(store.root / "opencode" / "opencode-sbx.db")) as db:
        db.execute(
            "CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, "
            "time_created INTEGER, time_updated INTEGER, data TEXT)"
        )
        db.execute(
            "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?)",
            ("msg-1", "ses-oc", "assistant", NOON_MS, NOON_MS, json.dumps(message)),
        )
        db.commit()
    with contextlib.closing(sqlite3.connect(store.root / "conversations" / "conv.db")) as db:
        db.execute("CREATE TABLE gen_metadata (idx INTEGER, data BLOB)")
        db.execute("INSERT INTO gen_metadata VALUES (?, ?)", (0, _antigravity_gen_metadata()))
        db.commit()


def test_harness_settings_grant_usage_access_to_every_provider_registry_driver(tmp_path, monkeypatch):
    binary = tmp_path / "t3"
    binary.write_text("", encoding="utf-8")
    captured: dict[str, dict] = {}

    class FakeProcess:
        returncode = 1

        def poll(self):
            return 1

        def terminate(self):
            return None

        def wait(self, timeout=None):
            return 1

    def fake_popen(_args, **kwargs):
        base = Path(kwargs["env"]["T3CODE_HOME"])
        captured["settings"] = json.loads((base / "userdata" / "settings.json").read_text())
        return FakeProcess()

    monkeypatch.setattr(t3_usage_harness, "T3_BINARY", binary)
    monkeypatch.setattr(t3_usage_harness.subprocess, "Popen", fake_popen)
    with pytest.raises(RuntimeError, match="T3 exited with status 1"):
        t3_usage_harness.usage_totals(minimal_env=True)

    instances = captured["settings"]["providerInstances"]
    assert set(instances) == {row.automation.driver for row in with_automation()}
    assert {"claudeAgent", "codex", "opencode", "antigravity"} <= set(instances)
    assert instances == {
        driver: {"driver": driver, "enabled": True, "usageAccess": "allowed"}
        for driver in instances
    }


@pytest.mark.native_t3
@pytest.mark.skipif(not T3_BINARY.is_file(), reason=f"{T3_BINARY} is not installed")
def test_report_refresh_counts_opencode_and_antigravity_from_host_data(tmp_path, monkeypatch):
    store = T3UsageStore(tmp_path)
    _write_provider_databases(store)
    # The default suite blocks operator HTTP; this test starts a local T3 server.
    monkeypatch.setattr(t3_usage_harness, "urlopen", real_urlopen, raising=False)

    report = T3UsageReportService(store).refresh(time_zone="UTC")

    by_provider = {bucket["provider"]: bucket for bucket in report["buckets"]}
    assert set(by_provider) == {"opencode", "antigravity"}
    for provider, model in (("opencode", "deepseek-v4.1-flash"), ("antigravity", "gemini-4-hydrogen")):
        bucket = by_provider[provider]
        assert bucket["model"] == model
        assert bucket["day"] == "2026-12-06"
        assert bucket["records"] == 1
        assert bucket["cost_usd"] > 0
        assert bucket["totals"] == {
            "input_tokens": 1000,
            "cached_input_tokens": 200,
            "cache_creation_tokens": 0,
            "output_tokens": 120,
            "reasoning_tokens": 20,
        }
