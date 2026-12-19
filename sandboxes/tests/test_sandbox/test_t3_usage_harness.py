"""Integration checks for the isolated T3 usage verification harness."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pytest

_HARNESS_PATH = Path(__file__).resolve().parents[2] / "scripts/t3_usage_harness.py"
_SPEC = importlib.util.spec_from_file_location("t3_usage_harness", _HARNESS_PATH)
harness = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(harness)

_SYNTHETIC_ROOTS = {
    "/synthetic/.claude-profile": ("CLAUDE_CONFIG_DIR", ".claude-profile"),
    "/synthetic/.codex-profile": ("CODEX_HOME", ".codex-profile"),
}


class TestT3UsageHarness(unittest.TestCase):
    def test_missing_binary_is_reported_without_starting_server(self):
        with patch.object(harness, "T3_BINARY", Path("/missing/t3")):
            with self.assertRaises(FileNotFoundError):
                harness.usage_totals()

    @pytest.mark.native_t3
    @unittest.skipUnless(harness.T3_BINARY.is_file(), "T3 Code binary is not installed")
    def test_synthetic_transcript_totals_survive_removal_without_host_cache(self):
        with tempfile.TemporaryDirectory(prefix="t3-usage-synth-", ignore_cleanup_errors=True) as temporary:
            scratch = Path(temporary)
            self._write_synthetic_transcripts(scratch)
            parity = harness.usage_totals(
                transcript_sources={
                    ".claude-profile/projects": scratch / "claude-projects",
                    ".codex-profile/sessions": scratch / "codex-sessions",
                },
                provider_roots=_SYNTHETIC_ROOTS,
                remove_transcripts_after_query=True,
            )
            self.assertTrue(parity["withTranscripts"]["byProviderModelDay"])
            self.assertEqual(
                parity["withTranscripts"]["byProviderModelDay"],
                parity["withoutTranscripts"]["byProviderModelDay"],
            )
            self.assertGreater(parity["codexCache"]["profileCacheEntries"], 0)
            self.assertEqual(
                parity["codexCache"]["profileCacheEntries"],
                parity["codexCache"]["entriesWithoutTranscripts"],
            )

    @pytest.mark.native_t3
    @unittest.skipUnless(harness.T3_BINARY.is_file(), "T3 Code binary is not installed")
    def test_a_saved_scan_cache_answers_the_same_totals_without_transcripts(self):
        with tempfile.TemporaryDirectory(prefix="t3-usage-cache-fixture-", ignore_cleanup_errors=True) as temporary:
            scratch = Path(temporary)
            self._write_synthetic_transcripts(scratch)
            sources = {
                ".claude-profile/projects": scratch / "claude-projects",
                ".codex-profile/sessions": scratch / "codex-sessions",
            }
            cache_dir = scratch / "cache"
            # The first run scans the transcripts. T3 writes its scan cache when it stops, and the harness exports it.
            harness.usage_totals(transcript_sources=sources, provider_roots=_SYNTHETIC_ROOTS, export_cache_dir=cache_dir)
            self.assertTrue(list(cache_dir.glob("usage-scan-cache-*.json")), "the first run must save a scan cache")
            # The second run starts from that saved cache, and the transcripts are removed before its second query.
            parity = harness.usage_totals(
                cache_dir,
                transcript_sources=sources,
                provider_roots=_SYNTHETIC_ROOTS,
                remove_transcripts_after_query=True,
            )
            self.assertEqual(
                self._provider_model_day_totals(parity["withTranscripts"]),
                self._provider_model_day_totals(parity["withoutTranscripts"]),
            )
            codex_buckets = [
                bucket for bucket in parity["withoutTranscripts"]["buckets"]
                if bucket.get("provider") == "codex"
            ]
            self.assertTrue(codex_buckets, "Codex profile usage should survive absent transcripts")
            self.assertGreater(parity["codexCache"]["profileCacheEntries"], 0)
            self.assertEqual(
                parity["codexCache"]["profileCacheEntries"],
                parity["codexCache"]["entriesWithoutTranscripts"],
            )

    @staticmethod
    def _write_synthetic_transcripts(scratch: Path) -> None:
        claude_proj = scratch / "claude-projects/proj-a"
        codex_sess = scratch / "codex-sessions/2026/12/04"
        claude_proj.mkdir(parents=True)
        codex_sess.mkdir(parents=True)
        (claude_proj / "chat.jsonl").write_text(
            json.dumps({
                "type": "assistant",
                "timestamp": "2026-12-04T12:00:00.000Z",
                "sessionId": "s-c",
                "requestId": "r-1",
                "message": {
                    "id": "m-1",
                    "model": "claude-sonnet-4-5",
                    "usage": {"input_tokens": 120, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 30},
                },
            }) + "\n",
            encoding="utf-8",
        )
        (codex_sess / "rollout-demo.jsonl").write_text(
            "\n".join([
                json.dumps({"type": "session_meta", "timestamp": "2026-12-04T12:00:00.000Z", "payload": {"id": "s-x"}}),
                json.dumps({"type": "turn_context", "timestamp": "2026-12-04T12:00:01.000Z", "payload": {"model": "gpt-5.4", "turn_id": "t-1"}}),
                json.dumps({
                    "type": "token_usage_record",
                    "timestamp": "2026-12-04T12:00:02.000Z",
                    "payload": {"response_id": "r-x1", "usage": {"input_tokens": 200, "cached_input_tokens": 50, "output_tokens": 40, "reasoning_output_tokens": 10}},
                }),
            ]) + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def _provider_model_day_totals(summary: dict) -> list[dict]:
        return sorted(
            ({key: bucket.get(key) for key in ("provider", "model", "day", "totals", "costUsd")}
             for bucket in summary["buckets"]),
            key=lambda item: (item["provider"], item["model"], item["day"]),
        )


if __name__ == "__main__":
    unittest.main()
