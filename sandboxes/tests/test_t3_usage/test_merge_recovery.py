"""Strict, verified merges for recovered T3 usage histories."""

from __future__ import annotations

import json
from pathlib import Path
import tarfile
from urllib.request import urlopen as real_urlopen

import pytest

from shared import t3_usage_layout
from sandbox.t3_usage._cli import main as cli_main
from sandbox.t3_usage._migrate import import_usage_dirs
from sandbox.t3_usage._merge import merge_usage_dirs
from sandbox.t3_usage._verify import _query_totals_for_dir, verify_combined_usage
from scripts import t3_usage_harness

STAMP = 1796731200
PATH_SHARED = "/root/.codex-profile/sessions/shared.jsonl"


def _entry(
    tokens: int, key: str, *, stamp: int = STAMP, provider: str = "codex"
) -> dict:
    """A current-shape T3 scan-cache entry whose row identity is `key`."""
    return {
        "s": 1,
        "m": stamp * 1000,
        "p": provider,
        "r": [
            [
                stamp * 1000,
                0,
                0,
                tokens,
                0,
                0,
                tokens,
                0,
                key,
                None,
                0,
                None,
            ]
        ],
        "t": [],
        "mr": 0,
        "o": 1,
        "gl": 0,
        "gh": 0,
        "cs": None,
    }


def _write_usage(root: Path, files: dict[str, dict], *, providers=("codex",)) -> None:
    (root / "cache").mkdir(parents=True, exist_ok=True)
    (root / ".usage-layout").write_text("records-1\n", encoding="utf-8")
    sources = {
        f"{provider}\0/root/.codex-profile": {
            "dir": "/root/.codex-profile",
            "volumeId": "",
        }
        for provider in providers
    }
    (root / "cache/usage-scan-cache-v17.json").write_text(
        json.dumps(
            {
                "version": 17,
                "files": files,
                "sources": sources,
                "models": ["gpt-6.2-sol"],
                "sessions": ["shared"],
            }
        ),
        encoding="utf-8",
    )


def test_strict_import_refuses_divergent_same_path_history_before_mutating_target(
    tmp_path,
):
    baseline = tmp_path / "baseline"
    source = tmp_path / "source"
    target = tmp_path / "target"
    _write_usage(baseline, {PATH_SHARED: _entry(100, "shared-baseline")})
    _write_usage(
        source,
        {
            PATH_SHARED: _entry(200, "shared-diverged"),
            "/root/.codex-profile/sessions/new.jsonl": _entry(300, "new"),
        },
    )
    import_usage_dirs([baseline], target, verify=False)
    before = (target / "cache/usage-scan-cache-v17.json").read_bytes()

    with pytest.raises(t3_usage_layout.MergeConflict, match="shared.jsonl"):
        import_usage_dirs([source], target, verify=False)

    assert (target / "cache/usage-scan-cache-v17.json").read_bytes() == before
    assert not any((target / "conversations").iterdir())


def test_strict_import_keeps_the_superset_for_the_same_transcript(tmp_path):
    baseline = tmp_path / "baseline"
    source = tmp_path / "source"
    target = tmp_path / "target"
    older = _entry(100, "row-1")
    newer = {
        **older,
        "r": older["r"] + [_entry(200, "row-2")["r"][0]],
    }
    _write_usage(baseline, {PATH_SHARED: older})
    _write_usage(
        source,
        {
            PATH_SHARED: newer,
            "/root/.codex-profile/sessions/new.jsonl": _entry(300, "row-3"),
        },
    )
    import_usage_dirs([baseline], target, verify=False)
    import_usage_dirs([source], target, verify=False)

    merged = json.loads((target / "cache/usage-scan-cache-v17.json").read_text())
    assert set(merged["files"]) == {
        PATH_SHARED,
        "/root/.codex-profile/sessions/new.jsonl",
    }
    rows = merged["files"][PATH_SHARED]["r"]
    keys = {row[8] for row in rows}
    assert keys == {"row-1", "row-2"}


def test_verification_compares_creation_tokens_and_records_exactly(
    tmp_path, monkeypatch
):
    expected = tmp_path / "expected"
    target = tmp_path / "target"
    expected.mkdir()
    target.mkdir()
    baseline = {
        ("codex", "gpt-6.2-sol", "2026-12-08"): {
            "totals": {
                "uncachedInputTokens": 10,
                "cachedInputTokens": 2,
                "cacheCreationTokens": 5,
                "outputTokens": 3,
                "reasoningTokens": 1,
            },
            "records": 2,
        }
    }
    actual = {
        ("codex", "gpt-6.2-sol", "2026-12-08"): {
            "totals": {
                "uncachedInputTokens": 10,
                "cachedInputTokens": 2,
                "cacheCreationTokens": 0,
                "outputTokens": 3,
                "reasoningTokens": 1,
            },
            "records": 2,
        }
    }
    binary = tmp_path / "t3"
    binary.write_text("")
    monkeypatch.setattr("sandbox.t3_usage._verify.T3_BINARY", binary)
    monkeypatch.setattr(
        "sandbox.t3_usage._verify._query_totals_for_dir",
        lambda path, **_kwargs: {
            "profile": baseline if path.name == "expected" else actual
        },
    )

    result = verify_combined_usage([], target, exact=True)

    assert result["matched"] is False
    assert result["mismatches"][0]["metric"] == "cacheCreationTokens"

    actual[("codex", "gpt-6.2-sol", "2026-12-08")]["totals"]["cacheCreationTokens"] = 5
    actual[("codex", "gpt-6.2-sol", "2026-12-08")]["records"] = 1
    result = verify_combined_usage([], target, exact=True)
    assert result["mismatches"][0]["metric"] == "records"


def test_merge_cli_writes_an_archive_without_verification(tmp_path):
    baseline = tmp_path / "baseline"
    source = tmp_path / "source"
    output = tmp_path / "merged.tar.gz"
    _write_usage(baseline, {PATH_SHARED: _entry(100, "shared")})
    _write_usage(
        source,
        {
            PATH_SHARED: _entry(100, "shared"),
            "/root/.codex-profile/sessions/new.jsonl": _entry(200, "new"),
        },
    )

    assert (
        cli_main(
            [
                "merge",
                "--state-dir",
                str(tmp_path),
                "--baseline-dir",
                str(baseline),
                "--from-dir",
                str(source),
                "--output",
                str(output),
                "--no-verify",
            ]
        )
        == 0
    )

    assert output.is_file()
    with tarfile.open(output, "r:gz") as archive:
        assert "cache/usage-scan-cache-v17.json" in archive.getnames()


@pytest.mark.native_t3
@pytest.mark.skipif(
    not t3_usage_harness.T3_BINARY.is_file(), reason="T3 binary is not installed"
)
def test_merge_preserves_baseline_dedupes_overlap_and_repeats_without_changes(tmp_path, monkeypatch):
    baseline = tmp_path / "baseline"
    later = tmp_path / "later"
    earlier = tmp_path / "earlier"
    staging = tmp_path / "staging"
    _write_usage(baseline, {PATH_SHARED: _entry(100, "shared")})
    _write_usage(
        later,
        {
            PATH_SHARED: _entry(100, "shared"),
            "/root/.codex-profile/sessions/later.jsonl": _entry(200, "later"),
        },
    )
    _write_usage(
        earlier,
        {
            PATH_SHARED: _entry(100, "shared"),
            "/root/.codex-profile/sessions/earlier.jsonl": _entry(300, "earlier"),
        },
    )

    # The suite-wide guard replaces urllib's opener; this test starts a local T3 server.
    monkeypatch.setattr(t3_usage_harness, "urlopen", real_urlopen, raising=False)
    result = merge_usage_dirs(baseline, [later, earlier], staging, verify=True)

    assert result["verified"] is True
    assert result["verification"]["matched"] is True
    assert result["repeat_import"]["matched"] is True
    totals = _query_totals_for_dir(staging, with_transcripts=False)
    flat = next(iter(totals.values()))
    shared = flat[("codex", "gpt-6.2-sol", "2026-12-08")]
    assert shared["records"] == 3
    assert shared["totals"]["uncachedInputTokens"] == 600

    import_usage_dirs([later, earlier], staging, verify=False)
    assert (
        verify_combined_usage([baseline, later, earlier], staging, exact=True)[
            "matched"
        ]
        is True
    )
