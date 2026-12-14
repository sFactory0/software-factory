"""A Sign-in sandbox counts the usage cached under another sandbox's profile path (ADR 0156 amendment, issue #381).

T3 Code counts a cached entry only while its path lies inside a directory it scans, and it scans a Sign-in volume
at its resolved path. The shared cache keeps canonical keys, and each sandbox maps them to its own scan root."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pytest

from shared import t3_usage_layout, t3_usage_roots as roots
from shared.t3_usage_sync import T3UsageSync

CODEX = "/root/.codex-profile/sessions"
CLAUDE = "/root/.claude-profile/projects"
_HARNESS = Path(__file__).resolve().parents[2] / "scripts/t3_usage_harness.py"
_SPEC = importlib.util.spec_from_file_location("t3_usage_harness", _HARNESS)
harness = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(harness)


def _entry(provider: str, dedupe: str, session: int = 0) -> dict:
    row = [1_796_000_000_000, 0, session, 10, 0, 0, 10, 0, dedupe, 0.5, 0]
    return {"s": 128, "m": 1, "p": provider, "r": [row], "t": [], "mr": 0, "o": 128, "gl": 0, "gh": 0, "cs": None}


def _cache(files: dict, sessions: tuple[str, ...] = ("s-1", "s-2", "s-3", "s-4")) -> dict:
    return {"version": 17, "files": files, "sources": {}, "models": ["gpt-6-luna"], "sessions": list(sessions)}


class TestRootMapping(unittest.TestCase):
    def test_a_sign_in_root_resolves_through_the_symlink_a_modal_volume_uses(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            volumes = {name: base / f"vo-{name}" for name in ("codex", "claude")}
            for name, volume in volumes.items():
                volume.mkdir()
                (base / f"{name}-link").symlink_to(volume)
            env = {"CODEX_HOME": str(base / "codex-link"), "CLAUDE_CONFIG_DIR": str(base / "claude-link")}
            self.assertEqual(roots.scan_roots(env), {
                CODEX: str(volumes["codex"].resolve() / "sessions"),
                CLAUDE: str(volumes["claude"].resolve() / "projects"),
            })

    def test_a_root_that_already_agrees_and_a_missing_sign_in_map_nothing(self):
        self.assertEqual(roots.scan_roots({}), {})
        self.assertEqual(roots.scan_roots({"CODEX_HOME": "/root/.codex-profile"}), {})

    def test_keys_move_below_a_root_only_at_a_path_boundary_and_the_longest_root_wins(self):
        mapping = {CODEX: "/vol/a/sessions", f"{CODEX}/2026": "/elsewhere"}
        files = {f"{CODEX}/2025/a.jsonl": 1, f"{CODEX}/2026/b.jsonl": 2, f"{CODEX}-old/c.jsonl": 3}
        self.assertEqual(
            roots.to_local(files, mapping),
            {"/vol/a/sessions/2025/a.jsonl": 1, "/elsewhere/b.jsonl": 2, f"{CODEX}-old/c.jsonl": 3},
        )

    def test_local_keys_return_to_the_canonical_root_and_back(self):
        mapping = {CODEX: "/vol/a/sessions"}
        canonical = {f"{CODEX}/2026/12/04/x.jsonl": _entry("codex", "x")}
        local = roots.to_local(canonical, mapping)
        self.assertEqual(list(local), ["/vol/a/sessions/2026/12/04/x.jsonl"])
        self.assertEqual(roots.to_canonical(local, mapping), canonical)

    def test_keys_an_older_sandbox_wrote_under_its_volume_path_become_canonical(self):
        files = {
            "/__modal/volumes/vo-A/sessions/2026/x.jsonl": _entry("codex", "x"),
            "/__modal/volumes/vo-B/projects/-work/u.jsonl": _entry("claude", "u"),
            "/__modal/volumes/vo-C/sessions/2026/not-codex.jsonl": _entry("claude", "n"),
            "/__modal/volumes/vo-D/other/y.jsonl": _entry("codex", "y"),
        }
        self.assertEqual(sorted(roots.to_canonical(files, {})), sorted([
            f"{CODEX}/2026/x.jsonl", f"{CLAUDE}/-work/u.jsonl",
            "/__modal/volumes/vo-C/sessions/2026/not-codex.jsonl", "/__modal/volumes/vo-D/other/y.jsonl",
        ]))

    def test_a_document_that_needs_no_change_is_returned_unchanged(self):
        document = _cache({f"{CODEX}/a.jsonl": _entry("codex", "a")})
        self.assertIs(roots.canonicalize(document), document)
        self.assertIs(roots.localize(document, {}), document)


class TestSharedCacheAcrossSandboxes(unittest.TestCase):
    """Two sandboxes whose Sign-in volumes resolve to different paths share one history."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.storage = self.base / "storage"
        (self.storage / "cache").mkdir(parents=True)
        (self.storage / t3_usage_layout.MARKER).write_text("records-1\n")
        self.shared = {
            f"{CODEX}/2026/12/01/rollout-c1.jsonl": _entry("codex", "c1", 0),
            f"{CLAUDE}/-work/l1.jsonl": _entry("claude", "l1", 1),
            "/root/.codex/sessions/2026/12/01/rollout-d1.jsonl": _entry("codex", "d1", 2),
        }
        (self.storage / "cache/usage-scan-cache-v17.json").write_text(json.dumps(_cache(self.shared)))

    def tearDown(self):
        self.temp.cleanup()

    def sandbox(self, name: str, *, signed_in: bool = True):
        home, volume = self.base / f"{name}-home", self.base / f"vo-{name}"
        home.mkdir()
        volume.mkdir()
        (self.base / f"{name}-link").symlink_to(volume)
        env = {"SANDBOX_NAME": name, **({"CODEX_HOME": str(self.base / f"{name}-link")} if signed_in else {})}
        sync = T3UsageSync(self.storage, self.base / f"{name}-userdata", home_dir=home)
        return sync, env, volume.resolve(), home.resolve()

    def local_keys(self, sync) -> list[str]:
        return sorted(json.loads((sync.userdata_dir / "usage-scan-cache-v17.json").read_text())["files"])

    def run_sync(self, sync, env, method: str):
        with patch.dict(os.environ, env):
            return getattr(sync, method)()

    def test_a_sign_in_sandbox_counts_the_history_other_sandboxes_recorded(self):
        sync, env, volume, home = self.sandbox("a")
        self.run_sync(sync, env, "hydrate")
        self.assertEqual(self.local_keys(sync), sorted([
            f"{volume}/sessions/2026/12/01/rollout-c1.jsonl",
            f"{CLAUDE}/-work/l1.jsonl",  # no Claude Sign-in here, so T3 Code does not scan that root
            "/root/.codex/sessions/2026/12/01/rollout-d1.jsonl",  # the default root already agrees
        ]))

    def test_without_a_sign_in_the_keys_stay_canonical_and_only_the_default_root_is_counted(self):
        sync, env, _, _ = self.sandbox("default", signed_in=False)
        self.run_sync(sync, env, "hydrate")
        self.assertEqual(self.local_keys(sync), sorted(self.shared))

    def test_what_one_sandbox_adds_reaches_another_under_the_others_own_root(self):
        a, env_a, vol_a, _ = self.sandbox("a")
        self.run_sync(a, env_a, "hydrate")
        cache = json.loads((a.userdata_dir / "usage-scan-cache-v17.json").read_text())
        cache["files"][f"{vol_a}/sessions/2026/12/05/rollout-new.jsonl"] = _entry("codex", "new", 3)
        (a.userdata_dir / "usage-scan-cache-v17.json").write_text(json.dumps(cache))
        self.run_sync(a, env_a, "sync")

        delta = json.loads((self.storage / "cache/deltas/a.json").read_text())
        self.assertEqual(list(delta["files"]), [f"{CODEX}/2026/12/05/rollout-new.jsonl"])

        b, env_b, vol_b, _ = self.sandbox("b")
        self.run_sync(b, env_b, "hydrate")
        keys = self.local_keys(b)
        self.assertIn(f"{vol_b}/sessions/2026/12/05/rollout-new.jsonl", keys)
        self.assertIn(f"{vol_b}/sessions/2026/12/01/rollout-c1.jsonl", keys)
        self.assertEqual(len(keys), len(set(keys)))
        self.assertFalse([key for key in keys if str(vol_a) in key])

    def test_a_sandbox_rediscovering_a_recorded_transcript_does_not_count_it_twice(self):
        sync, env, volume, _ = self.sandbox("a")
        self.run_sync(sync, env, "hydrate")
        scanned = f"{volume}/sessions/2026/12/01/rollout-c1.jsonl"
        self.assertEqual(self.local_keys(sync).count(scanned), 1)
        self.run_sync(sync, env, "sync")
        self.assertFalse((self.storage / "cache/deltas/a.json").exists())  # nothing new, so no delta

    def test_keys_an_older_sandbox_wrote_under_its_volume_path_are_read_and_compacted_as_canonical(self):
        legacy = _cache({"/__modal/volumes/vo-OLD/sessions/2026/12/03/rollout-old.jsonl": _entry("codex", "old", 3)})
        (self.storage / "cache/deltas").mkdir()
        (self.storage / "cache/deltas/older.json").write_text(json.dumps(legacy))
        sync, env, volume, _ = self.sandbox("b")
        self.run_sync(sync, env, "hydrate")
        self.assertIn(f"{volume}/sessions/2026/12/03/rollout-old.jsonl", self.local_keys(sync))
        self.assertEqual(t3_usage_layout.compact(self.storage / "cache"), 1)
        base = json.loads((self.storage / "cache/usage-scan-cache-v17.json").read_text())["files"]
        self.assertIn(f"{CODEX}/2026/12/03/rollout-old.jsonl", base)
        self.assertFalse([key for key in base if key.startswith("/__modal/")])


def _codex_records(totals: dict) -> int:
    return sum(item["records"] for item in totals["byProviderModelDay"] if item["provider"] == "codex")


@unittest.skipUnless(harness.T3_BINARY.is_file(), "T3 0.1.11 binary is not installed")
@pytest.mark.native_t3
class TestRealT3WithAResolvedSignInRoot(unittest.TestCase):
    """The S2/S3 harness scans real directories, so it could not show a root that resolves through a symlink."""

    def test_the_recorded_history_is_counted_only_after_the_keys_follow_the_resolved_root(self):
        with tempfile.TemporaryDirectory(prefix="t3-usage-roots-", ignore_cleanup_errors=True) as temporary:
            scratch = Path(temporary)
            transcript = scratch / "transcripts/2026/12/04"
            transcript.mkdir(parents=True)
            (transcript / "rollout-demo.jsonl").write_text("\n".join([
                json.dumps({"type": "session_meta", "timestamp": "2026-12-04T12:00:00.000Z", "payload": {"id": "s-x"}}),
                json.dumps({"type": "turn_context", "timestamp": "2026-12-04T12:00:01.000Z",
                            "payload": {"model": "gpt-5.4", "turn_id": "t-1"}}),
                json.dumps({"type": "token_usage_record", "timestamp": "2026-12-04T12:00:02.000Z",
                            "payload": {"response_id": "r-x1", "usage": {"input_tokens": 200, "cached_input_tokens": 50,
                                                                            "output_tokens": 40, "reasoning_output_tokens": 10}}}),
            ]) + "\n")
            exported = scratch / "exported"
            recorded = harness.usage_totals(
                transcript_sources={".codex-profile/sessions": scratch / "transcripts"},
                provider_roots={"/root/.codex-profile": ("CODEX_HOME", ".codex-profile")},
                export_cache_dir=exported,
            )
            expected = _codex_records(recorded)
            self.assertGreater(expected, 0)

            storage = scratch / "volume"
            (storage / "cache").mkdir(parents=True)
            # Follow the scan-cache version the binary exported (v17 in 0.1.11, v18 in 0.1.15).
            exported_cache = next(exported.glob("usage-scan-cache-v*.json"))
            (storage / "cache" / exported_cache.name).write_text(exported_cache.read_text())
            (storage / t3_usage_layout.MARKER).write_text("records-1\n")
            volume = scratch / "vo-resolved"
            (volume / "sessions").mkdir(parents=True)
            link = scratch / "codex-home"
            link.symlink_to(volume)

            sync = T3UsageSync(storage, scratch / "userdata", home_dir=scratch / "home")
            with patch.dict(os.environ, {"CODEX_HOME": str(link), "SANDBOX_NAME": "sandbox"}):
                sync.hydrate()
            env = {"CODEX_HOME": str(link)}
            unmapped = harness.usage_totals(cache_source=storage / "cache", provider_roots={}, env_overrides=env)
            mapped = harness.usage_totals(cache_source=scratch / "userdata", provider_roots={}, env_overrides=env)
            self.assertEqual(_codex_records(unmapped), 0)  # the defect: canonical keys lie outside the scanned root
            self.assertEqual(_codex_records(mapped), expected)


if __name__ == "__main__":
    unittest.main()
