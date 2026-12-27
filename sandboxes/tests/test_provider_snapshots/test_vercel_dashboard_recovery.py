"""Recovery of an uncertain Vercel dashboard submission (issue #531)."""

from __future__ import annotations

import pytest

from sandbox.vercel._service import VercelError

from .test_vercel_dashboards import COMMIT, PROJECT, READY, Harness


def test_a_failure_after_upload_keeps_the_attempt_and_requires_recovery(tmp_path):
    failure = VercelError("The Vercel CLI timed out after 900s; the deployment outcome is uncertain.", status=504)
    harness = Harness(tmp_path, states=READY, source_error=failure)

    with pytest.raises(VercelError) as error:
        harness.service.deploy(COMMIT)

    assert error.value is failure
    data = harness.service.status()["data"]
    assert harness.source.calls == [(COMMIT, PROJECT)]
    assert data["complete"] is False
    assert data["submission_attempts"]["dashboard"]["state"] == "uncertain"
    assert "timed out" in data["submission_attempts"]["dashboard"]["error"]

    with pytest.raises(VercelError) as blocked:
        harness.service.deploy(COMMIT)

    assert blocked.value.status == 409
    assert "explicit recovery" in str(blocked.value)
    assert harness.source.calls == [(COMMIT, PROJECT)]

    harness.source.error = None
    recovered = harness.service.deploy(COMMIT, recover=True)

    assert harness.source.calls == [(COMMIT, PROJECT), (COMMIT, PROJECT)]
    assert recovered["data"]["submission_attempts"] == {}
    assert set(recovered["data"]["deployments"]) == {"dashboard"}
    assert harness.service.refresh()["data"]["complete"] is True


def test_an_uncertain_attempt_reuses_a_matching_provider_deployment(tmp_path):
    harness = Harness(tmp_path, states=READY)
    harness.api.rows[PROJECT] = [{
        "uid": "dpl-adopted", "url": "adopted.vercel.app", "readyState": "READY",
        "meta": {"factoryCommit": COMMIT},
    }]
    harness.api.states["dpl-adopted"] = {
        "id": "dpl-adopted", "url": "adopted.vercel.app", "readyState": "READY",
    }
    harness.snapshots.save_success("vercel-dashboards", "live", {
        "commit": COMMIT,
        "deployments": {},
        "deployment_commits": {},
        "complete": False,
        "submitted_at": "2026-12-19T00:00:00+00:00",
        "target_kinds": ["dashboard"],
        "submission_attempts": {
            "dashboard": {
                "commit": COMMIT, "project_id": PROJECT,
                "state": "uncertain", "error": "timeout",
            },
        },
    }, "2026-12-19T00:00:00+00:00")

    saved = harness.service.deploy(COMMIT)

    assert harness.source.calls == []
    assert saved["data"]["deployments"]["dashboard"]["id"] == "dpl-adopted"
    assert saved["data"]["deployment_commits"] == {"dashboard": COMMIT}
    assert saved["data"]["submission_attempts"] == {}


def test_a_failed_release_uploads_again_at_the_same_commit(tmp_path):
    harness = Harness(tmp_path, states=READY)
    harness.service.deploy(COMMIT)
    harness.api.states["dpl-prj-dashboard"]["readyState"] = "ERROR"
    harness.service.refresh()

    harness.source.states[PROJECT] = "READY"
    saved = harness.service.deploy(COMMIT)

    assert len(harness.source.calls) == 2
    assert saved["data"]["deployments"]["dashboard"]["state"] == "READY"
