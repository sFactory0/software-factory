"""Scoped Vercel dashboard refresh preserves unrequested state and reports failures."""

from __future__ import annotations

from sandbox.vercel._client import VercelApiError

from .test_vercel_dashboards import COMMIT, Harness, PROJECT


def test_a_scoped_refresh_only_probes_the_dashboard(tmp_path):
    harness = Harness(tmp_path, states={PROJECT: "READY"})
    harness.service.deploy(COMMIT)
    verified = harness.service.refresh()
    assert verified["data"]["complete"] is True
    harness.api.deployment_calls.clear()
    harness.health.calls.clear()
    harness.api.states["dpl-prj-dashboard"]["readyState"] = "ERROR"

    scoped = harness.service.refresh(kinds=["dashboard"])

    assert harness.api.deployment_calls == ["dpl-prj-dashboard"]
    assert [url for url, _ in harness.health.calls] == []
    assert scoped["data"]["deployments"]["dashboard"]["verified"] is False
    assert scoped["error"] is None


def test_an_unknown_kind_is_refused(tmp_path):
    harness = Harness(tmp_path, states={PROJECT: "READY"})
    harness.service.deploy(COMMIT)
    try:
        harness.service.refresh(kinds=["deployer"])
    except Exception as exc:  # noqa: BLE001
        assert "Unknown Vercel dashboard kind" in str(exc)
    else:
        raise AssertionError("unknown kinds must be refused")


def test_a_refresh_failure_keeps_the_saved_payload_and_reports_the_error(tmp_path):
    harness = Harness(tmp_path, states={PROJECT: "READY"})
    harness.service.deploy(COMMIT)
    saved = harness.service.refresh()
    harness.api.provider_error = VercelApiError("provider unavailable", status=503)

    failed = harness.service.refresh(kinds=["dashboard"])

    assert failed["available"] is True
    assert failed["data"] == saved["data"]
    assert failed["refreshed_at"] == saved["refreshed_at"]
    assert failed["attempted_at"] is not None
    assert "provider unavailable" in failed["error"]
