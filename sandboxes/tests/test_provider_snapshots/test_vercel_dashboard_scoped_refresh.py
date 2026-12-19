"""Scoped Vercel dashboard refresh preserves unrequested project state and errors."""

from __future__ import annotations

from sandbox.vercel._client import VercelApiError

from .test_vercel_dashboards import COMMIT, PROJECTS, Harness


def test_scoped_refresh_only_probes_and_updates_the_requested_kind(tmp_path):
    harness = Harness(tmp_path, states={"prj-dashboard": "READY", "prj-deployer": "READY"})
    harness.service.deploy(COMMIT)
    verified = harness.service.refresh()
    assert verified["data"]["complete"] is True
    harness.api.deployment_calls.clear()
    harness.health.calls.clear()
    harness.api.states["dpl-prj-deployer"]["readyState"] = "ERROR"
    harness.service.env["FACTORY_DEPLOYER_VERCEL_PROJECT_ID"] = ""

    scoped = harness.service.refresh(kinds=["dashboard"])

    assert harness.api.deployment_calls == ["dpl-prj-dashboard"]
    assert [url for url, _ in harness.health.calls] == ["https://apps.example.com/api/health"]
    assert scoped["data"]["deployments"]["dashboard"]["verified"] is True
    assert scoped["data"]["deployments"]["deployer"]["verified"] is True
    assert scoped["data"]["deployments"]["deployer"]["state"] == "READY"
    assert scoped["data"]["complete"] is True
    assert scoped["error"] is None


def test_scoped_refresh_failure_keeps_the_saved_payload_and_reports_the_error(tmp_path):
    harness = Harness(tmp_path, states={"prj-dashboard": "READY", "prj-deployer": "READY"})
    harness.service.deploy(COMMIT)
    saved = harness.service.refresh()
    harness.api.provider_error = VercelApiError("provider unavailable", status=503)

    failed = harness.service.refresh(kinds=["dashboard"])

    assert failed["available"] is True
    assert failed["data"] == saved["data"]
    assert failed["refreshed_at"] == saved["refreshed_at"]
    assert failed["attempted_at"] is not None
    assert "provider unavailable" in failed["error"]
