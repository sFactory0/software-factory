"""Saved provider snapshots and Vercel usage summaries."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from sandbox.provider_snapshots import ProviderSnapshotStore, SnapshotService
from sandbox.vercel._billing import BillingError, parse_jsonl, summarize
from sandbox.vercel._usage import VercelUsageService

pytestmark = pytest.mark.slow_sandbox


def _store(tmp_path):
    return ProviderSnapshotStore(tmp_path / "factory.db")


def test_read_never_calls_the_provider_and_failure_retains_the_last_success(tmp_path):
    calls: list[str] = []

    def fetch(scope: str) -> dict:
        calls.append(scope)
        if len(calls) == 1:
            return {"value": 7}
        raise BillingError("provider unavailable")

    service = SnapshotService(_store(tmp_path), "dataset", fetch)
    assert service.read("team:a").available is False
    assert calls == []

    first = service.refresh("team:a")
    assert first.available and first.data == {"value": 7} and first.error is None
    assert calls == ["team:a"]

    failed = service.refresh("team:a")
    assert failed.available and failed.data == {"value": 7}
    assert failed.refreshed_at == first.refreshed_at
    assert failed.error == "provider unavailable"
    assert failed.attempted_at is not None


def test_scopes_never_mix(tmp_path):
    service = SnapshotService(_store(tmp_path), "dataset", lambda scope: {"scope": scope})
    service.refresh("team:a")
    other = service.read("team:b")
    assert other.available is False and other.data is None


def test_focus_summary_keeps_missing_metrics_unavailable():
    rows = parse_jsonl(
        '{"ChargeCategory":"Usage","BilledCost":2.5,"EffectiveCost":2.0,'
        '"ChargePeriodStart":"2026-12-01T00:00:00Z","ServiceName":"Builds","ConsumedQuantity":3,"ConsumedUnit":"builds","BillingCurrency":"USD"}\n'
        '{"ChargeCategory":"Credit","BilledCost":-1.0,"EffectiveCost":-1.0,"BillingCurrency":"USD"}\n'
    )
    summary = summarize(
        rows, period_start="2026-12-01T00:00:00Z", period_end="2027-01-01T00:00:00Z",
        scope_label="Example team",
    )
    assert summary["available"] is True
    assert summary["currency"] == "USD"
    assert summary["billed"]["usage"] == 2.5
    assert summary["billed"]["credit"] == -1.0
    assert summary["billed"]["purchase"] is None
    assert summary["services"][0]["name"] == "Builds"
    assert summary["services"][0]["quantity"] == 3.0


def test_vercel_usage_reads_saved_data_without_a_billing_call(tmp_path):
    calls: list[tuple[str, str]] = []

    class Billing:
        def charges(self, start, end):
            calls.append(("charges", start))
            return parse_jsonl('{"ChargeCategory":"Usage","BilledCost":1.0,"EffectiveCost":1.0,"BillingCurrency":"USD"}')

        def contract_commitments(self, start, end):
            calls.append(("commitments", start))
            return []

    connection = {"team_id": "team-1", "team_name": "Example"}
    service = VercelUsageService(
        _store(tmp_path), lambda: connection, lambda: "token",
        clock=lambda: datetime(2026, 12, 13, tzinfo=UTC),
        billing_factory=lambda token, *, team_id=None: Billing(),
    )

    saved = service.snapshot()
    assert saved["available"] is False
    assert saved["scope"] == "team:team-1"
    assert saved["error"] == "No Vercel usage has been refreshed yet. Click Refresh."
    assert calls == []

    refreshed = service.refresh()
    assert refreshed["available"] is True
    assert refreshed["data"]["period_start"] == "2026-12-01T00:00:00Z"
    assert refreshed["data"]["billed"]["usage"] == 1.0
    assert calls == [("charges", "2026-12-01T00:00:00Z"), ("commitments", "2026-12-01T00:00:00Z")]
    assert service.snapshot()["data"] == refreshed["data"]
    assert calls == [("charges", "2026-12-01T00:00:00Z"), ("commitments", "2026-12-01T00:00:00Z")]


def test_usage_refresh_requires_a_connection(tmp_path):
    service = VercelUsageService(_store(tmp_path), lambda: None, lambda: "token")
    with pytest.raises(Exception, match="not connected"):
        service.refresh()


def test_usage_routes_read_saved_and_refresh_on_request(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sandbox.vercel._routes import create_router

    class Usage:
        def snapshot(self):
            return {"available": False, "error": "No Vercel usage has been refreshed yet."}

        def refresh(self):
            return {"available": True, "data": {"period_start": "2026-12-01T00:00:00Z"}}

    app = FastAPI()
    app.include_router(create_router(lambda: object(), usage=Usage()))
    client = TestClient(app)
    assert client.get("/api/vercel/usage").json()["available"] is False
    refreshed = client.post("/api/vercel/usage/refresh")
    assert refreshed.status_code == 200
    assert refreshed.json()["available"] is True

