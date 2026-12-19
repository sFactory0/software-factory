"""Tests for the Factory Dashboard's cached T3 Code usage report."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.request import urlopen as real_urlopen
import zoneinfo

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from sandbox.t3_usage import T3UsageReportService, T3UsageStore, create_router
from sandbox.t3_usage._report import (
    T3UsageTimeZoneError,
    aggregate_buckets,
    combine_provider_roots,
    normalize_time_zone,
)
from scripts import t3_usage_harness

T3_BINARY = Path("/opt/t3/t3")
NOON = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
NOON_MS = int(NOON.timestamp() * 1000)


def _entry(
    provider: str = "codex",
    *,
    tokens: int = 10,
    cached: int = 0,
    cache_creation: int = 0,
    output: int = 5,
    claude: bool = False,
) -> dict:
    """A T3 Code scan-cache entry with the current record-row shape."""
    if claude:
        row = [
            NOON_MS,
            0,
            0,
            tokens,
            cached,
            cache_creation,
            output,
            0,
            "synthetic:1",
            None,
            0,
            None,
            None,
            cached,
        ]
    else:
        row = [
            NOON_MS,
            0,
            0,
            tokens,
            cached,
            cache_creation,
            output,
            0,
            "synthetic:1",
            None,
            0,
            None,
        ]
    return {
        "s": 100,
        "o": 100,
        "m": float(NOON_MS),
        "mr": 0,
        "gl": 64,
        "gh": 123,
        "cs": None,
        "p": provider,
        "r": [row],
        "t": [],
    }


def _write_cache(
    store: T3UsageStore, files: dict[str, dict], models: list[str], sessions: list[str]
) -> None:
    store.ensure_initialized()
    (store.root / "cache" / "usage-scan-cache-v17.json").write_text(
        json.dumps(
            {
                "version": 17,
                "files": files,
                "sources": {},
                "models": models,
                "sessions": sessions,
            }
        ),
        encoding="utf-8",
    )


def test_usage_harness_minimal_env_drops_backend_credentials(tmp_path, monkeypatch):
    binary = tmp_path / "t3"
    binary.write_text("")
    captured: dict[str, str] = {}

    class FakeProcess:
        returncode = 1

        def poll(self):
            return 1

        def terminate(self):
            return None

        def wait(self, timeout=None):
            return 1

    def fake_popen(_args, **kwargs):
        captured.update(kwargs["env"])
        return FakeProcess()

    monkeypatch.setattr(t3_usage_harness, "T3_BINARY", binary)
    monkeypatch.setattr(t3_usage_harness.subprocess, "Popen", fake_popen)
    monkeypatch.setenv("GH_TOKEN", "operator-secret")
    monkeypatch.setenv("WEB_UI_PASSWORD", "dashboard-secret")

    with pytest.raises(RuntimeError, match="T3 exited with status 1"):
        t3_usage_harness.usage_totals(minimal_env=True)

    assert "GH_TOKEN" not in captured
    assert "WEB_UI_PASSWORD" not in captured
    assert "PATH" in captured


def test_combine_provider_roots_unions_transcript_paths_and_prefers_sign_in_entries():
    default_entry = {"p": "codex", "r": [["default"]]}
    profile_entry = {"p": "codex", "r": [["profile"]]}
    merged = {
        "version": 17,
        "files": {
            "/root/.codex/sessions/same.jsonl": default_entry,
            "/root/.codex/sessions/only-default.jsonl": default_entry,
            "/root/.codex-profile/sessions/same.jsonl": profile_entry,
            "/root/.claude/projects/only-default.jsonl": {"p": "claude"},
        },
    }

    combined = combine_provider_roots(merged)

    assert set(combined["files"]) == {
        "/root/.codex-profile/sessions/same.jsonl",
        "/root/.codex-profile/sessions/only-default.jsonl",
        "/root/.claude-profile/projects/only-default.jsonl",
    }
    assert (
        combined["files"]["/root/.codex-profile/sessions/same.jsonl"] is profile_entry
    )
    assert merged["files"]["/root/.codex/sessions/same.jsonl"] is default_entry


def test_aggregate_buckets_groups_sources_and_keeps_token_categories():
    buckets = [
        {
            "provider": "codex",
            "model": "gpt-6.2-sol",
            "day": "2026-12-06",
            "totals": {
                "uncachedInputTokens": 10,
                "cachedInputTokens": 20,
                "cacheCreationTokens": 1,
                "outputTokens": 5,
                "reasoningTokens": 2,
            },
            "costUsd": 0.25,
            "records": 1,
            "unpricedRecords": 0,
            "unpricedTokens": 0,
        },
        {
            "provider": "codex",
            "model": "gpt-6.2-sol",
            "day": "2026-12-06",
            "totals": {
                "uncachedInputTokens": 3,
                "cachedInputTokens": 4,
                "cacheCreationTokens": 0,
                "outputTokens": 6,
                "reasoningTokens": 0,
            },
            "costUsd": 0.5,
            "records": 2,
            "unpricedRecords": 1,
            "unpricedTokens": 9,
        },
    ]

    [bucket] = aggregate_buckets(buckets)

    assert bucket["totals"] == {
        "input_tokens": 13,
        "cached_input_tokens": 24,
        "cache_creation_tokens": 1,
        "output_tokens": 11,
        "reasoning_tokens": 2,
    }
    assert bucket["cost_usd"] == 0.75
    assert bucket["records"] == 3
    assert bucket["unpriced_records"] == 1
    assert bucket["unpriced_tokens"] == 9


def test_report_service_stages_cached_roots_and_keeps_last_report_on_failure(tmp_path):
    store = T3UsageStore(tmp_path)
    _write_cache(
        store,
        {
            "/root/.codex/sessions/same.jsonl": _entry(tokens=1),
            "/root/.codex-profile/sessions/same.jsonl": _entry(tokens=30),
            "/root/.codex/sessions/only-default.jsonl": _entry(tokens=7),
        },
        ["gpt-6.2-sol"],
        ["sess"],
    )
    conversation = store.root / "conversations" / "c1.db"
    conversation.write_bytes(b"sqlite-input")
    service = T3UsageReportService(store)

    def reader(cache_dir, data_dir, zone):
        assert zone == "Europe/London"
        assert cache_dir is not None
        cache = json.loads((cache_dir / "usage-scan-cache-v17.json").read_text())
        assert set(cache["files"]) == {
            "/root/.codex-profile/sessions/same.jsonl",
            "/root/.codex-profile/sessions/only-default.jsonl",
        }
        assert (
            cache["files"]["/root/.codex-profile/sessions/same.jsonl"]["r"][0][3] == 30
        )
        assert (data_dir / "conversations" / "c1.db").read_bytes() == b"sqlite-input"
        return {
            "buckets": [
                {
                    "provider": "codex",
                    "model": "gpt-6.2-sol",
                    "day": "2026-12-06",
                    "totals": {
                        "uncachedInputTokens": 37,
                        "cachedInputTokens": 0,
                        "cacheCreationTokens": 0,
                        "outputTokens": 2,
                        "reasoningTokens": 0,
                    },
                    "costUsd": 0.01,
                    "records": 2,
                    "unpricedRecords": 0,
                    "unpricedTokens": 0,
                }
            ]
        }

    service._summary_reader = reader
    report = service.refresh(time_zone="Europe/London")

    assert report["time_zone"] == "Europe/London"
    assert report["generated_at"].endswith("Z")
    assert report["buckets"][0]["totals"]["input_tokens"] == 37
    assert service.load() == report

    def failing_reader(_cache_dir, _data_dir, _zone):
        raise RuntimeError("T3 binary failed")

    service._summary_reader = failing_reader
    with pytest.raises(RuntimeError, match="T3 binary failed"):
        service.refresh(time_zone="Europe/London")
    assert service.load() == report


def test_time_zone_accepts_browser_alias_from_packaged_tzdata():
    """Slim host images omit legacy aliases; browsers can still report them."""
    original = zoneinfo.TZPATH
    zoneinfo.reset_tzpath([])
    zoneinfo.ZoneInfo.clear_cache()
    try:
        assert normalize_time_zone("Asia/Calcutta") == "Asia/Calcutta"
    finally:
        zoneinfo.reset_tzpath(original)
        zoneinfo.ZoneInfo.clear_cache()


def test_report_service_empty_store_and_invalid_time_zone(tmp_path):
    store = T3UsageStore(tmp_path)
    store.ensure_initialized()
    service = T3UsageReportService(store)

    def must_not_run(_cache_dir, _data_dir, _zone):
        raise AssertionError("T3 must not run without usage inputs")

    service._summary_reader = must_not_run
    report = service.refresh()
    assert report["buckets"] == []
    assert report["time_zone"] == "UTC"

    with pytest.raises(ValueError, match="Unknown time zone"):
        normalize_time_zone("Mars/Olympus")
    with pytest.raises(ValueError, match="Unknown time zone"):
        service.refresh(time_zone="Mars/Olympus")


class _FakeReportService:
    def __init__(self, report: dict | None = None) -> None:
        self.report = report
        self.error: Exception | None = None
        self.time_zone: str | None = None

    def load(self):
        return self.report

    def refresh(self, *, time_zone: str = "UTC"):
        self.time_zone = time_zone
        if self.error is not None:
            raise self.error
        return self.report


def _report_app(
    store: T3UsageStore, service: _FakeReportService, *, authorized: bool = True
) -> FastAPI:
    app = FastAPI()
    app.include_router(
        create_router(
            store_getter=lambda: store,
            management_permission=lambda _request: authorized,
            report_getter=lambda: service,
        )
    )
    return app


def _report() -> dict:
    return {
        "schema_version": 1,
        "generated_at": "2026-12-07T12:00:00Z",
        "time_zone": "UTC",
        "layout": "records-1",
        "buckets": [],
    }


def test_report_routes_require_management_auth_and_return_cached_or_refreshed_reports(
    tmp_path,
):
    store = T3UsageStore(tmp_path)
    service = _FakeReportService(_report())

    with TestClient(_report_app(store, service, authorized=False)) as client:
        assert client.get("/api/usage/report").status_code == 403
        assert (
            client.post(
                "/api/usage/report/refresh", json={"time_zone": "UTC"}
            ).status_code
            == 403
        )

    with TestClient(_report_app(store, service)) as client:
        cached = client.get("/api/usage/report")
        assert cached.status_code == 200
        assert cached.json() == {"report": _report()}
        refreshed = client.post(
            "/api/usage/report/refresh", json={"time_zone": "Europe/London"}
        )
        assert refreshed.status_code == 200
        assert refreshed.json() == {"report": _report()}
        assert service.time_zone == "Europe/London"
        client.post("/api/usage/report/refresh")
        assert service.time_zone == "UTC"


def test_report_refresh_route_maps_invalid_time_zone_to_400_and_reader_failure_to_502(
    tmp_path,
):
    store = T3UsageStore(tmp_path)
    service = _FakeReportService(_report())
    with TestClient(_report_app(store, service)) as client:
        service.error = T3UsageTimeZoneError("Unknown time zone: 'Mars/Olympus'")
        assert (
            client.post(
                "/api/usage/report/refresh", json={"time_zone": "Mars/Olympus"}
            ).status_code
            == 400
        )
        service.error = RuntimeError("T3 exited with status 1")
        failed = client.post("/api/usage/report/refresh", json={"time_zone": "UTC"})
        assert failed.status_code == 502
        assert "T3 exited with status 1" in failed.json()["detail"]


@pytest.mark.native_t3
@pytest.mark.skipif(not T3_BINARY.is_file(), reason=f"{T3_BINARY} is not installed")
def test_report_refresh_uses_t3_reader_for_combined_usage(tmp_path, monkeypatch):
    store = T3UsageStore(tmp_path)
    _write_cache(
        store,
        {
            "/root/.codex/sessions/default.jsonl": _entry(tokens=10, output=2),
            "/root/.codex-profile/sessions/signin.jsonl": _entry(tokens=20, output=3),
            "/root/.claude-profile/projects/chat.jsonl": _entry(
                "claude", tokens=2, cached=20, cache_creation=7, output=3, claude=True
            ),
        },
        ["gpt-6.2-sol", "claude-haiku-5-5"],
        ["sess"],
    )

    # The default suite blocks operator HTTP; this test deliberately starts a local T3 server.
    monkeypatch.setattr(t3_usage_harness, "urlopen", real_urlopen, raising=False)
    report = T3UsageReportService(store).refresh(time_zone="UTC")

    by_provider = {bucket["provider"]: bucket for bucket in report["buckets"]}
    assert set(by_provider) == {"codex", "claude"}
    assert by_provider["codex"]["totals"]["input_tokens"] == 30
    assert by_provider["codex"]["totals"]["output_tokens"] == 5
    assert by_provider["codex"]["records"] == 2
    assert by_provider["claude"]["totals"] == {
        "input_tokens": 2,
        "cached_input_tokens": 20,
        "cache_creation_tokens": 7,
        "output_tokens": 3,
        "reasoning_tokens": 0,
    }
    assert by_provider["claude"]["day"] == "2026-12-06"
    assert sum(bucket["cost_usd"] for bucket in report["buckets"]) > 0
