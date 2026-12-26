"""Checkpointed Vercel dashboard submission recovery (issue #531)."""

from __future__ import annotations

import pytest

from sandbox.vercel._dashboards import DATASET, SCOPE
from sandbox.vercel._service import VercelError

from .test_vercel_dashboards import COMMIT, OTHER, PROJECTS, READY, FakeHealth, Harness


def test_a_failure_after_the_first_upload_reuses_it_and_requires_recovery(tmp_path):
    failure = VercelError("The Vercel CLI timed out after 900s; the deployment outcome is uncertain.", status=504)
    harness = Harness(tmp_path, states=READY, source_errors={PROJECTS["deployer"]: failure})

    with pytest.raises(VercelError) as error:
        harness.service.deploy(COMMIT)

    assert error.value is failure
    data = harness.service.status()["data"]
    assert harness.source.calls == [(COMMIT, PROJECTS["dashboard"]), (COMMIT, PROJECTS["deployer"])]
    assert data["deployments"]["dashboard"]["id"] == "dpl-prj-dashboard"
    assert set(data["deployments"]) == {"dashboard"}
    assert data["deployment_commits"] == {"dashboard": COMMIT}
    assert data["complete"] is False
    assert data["submission_attempts"]["deployer"]["state"] == "uncertain"
    assert "timed out" in data["submission_attempts"]["deployer"]["error"]

    with pytest.raises(VercelError) as blocked:
        harness.service.deploy(COMMIT)

    assert blocked.value.status == 409
    assert "explicit recovery" in str(blocked.value)
    assert harness.source.calls == [(COMMIT, PROJECTS["dashboard"]), (COMMIT, PROJECTS["deployer"])]

    recovered = harness.service.deploy(COMMIT, recover=True)

    assert harness.source.calls == [
        (COMMIT, PROJECTS["dashboard"]), (COMMIT, PROJECTS["deployer"]), (COMMIT, PROJECTS["deployer"]),
    ]
    assert sorted(harness.api.env_sets) == [
        ("prj-dashboard", "FACTORY_INSTANCE_ROLE", "live"),
        ("prj-dashboard", "NEXT_PUBLIC_DASHBOARD_COMMIT", COMMIT),
        ("prj-deployer", "FACTORY_DEPLOYER_VERCEL_FINGERPRINT", ""),
        ("prj-deployer", "FACTORY_DEPLOYER_VERCEL_FINGERPRINT", ""),
        ("prj-deployer", "FACTORY_INSTANCE_ROLE", "live"),
        ("prj-deployer", "FACTORY_INSTANCE_ROLE", "live"),
        ("prj-deployer", "NEXT_PUBLIC_DASHBOARD_COMMIT", COMMIT),
        ("prj-deployer", "NEXT_PUBLIC_DASHBOARD_COMMIT", COMMIT),
    ]
    assert set(recovered["data"]["deployments"]) == {"dashboard", "deployer"}
    assert recovered["data"]["submission_attempts"] == {}
    assert harness.service.refresh()["data"]["complete"] is True


def test_retry_reuses_a_recorded_checkpoint_and_submits_only_the_missing_project(tmp_path):
    harness = Harness(tmp_path, states=READY)
    harness.service.deploy(COMMIT, kinds=["dashboard"])
    harness.source.calls.clear()
    harness.api.env_sets.clear()

    saved = harness.service.deploy(COMMIT)

    assert harness.source.calls == [(COMMIT, PROJECTS["deployer"])]
    assert harness.api.env_sets == [
        ("prj-deployer", "FACTORY_INSTANCE_ROLE", "live"),
        ("prj-deployer", "NEXT_PUBLIC_DASHBOARD_COMMIT", COMMIT),
        ("prj-deployer", "FACTORY_DEPLOYER_VERCEL_FINGERPRINT", ""),
    ]
    assert saved["data"]["deployment_commits"] == {"dashboard": COMMIT, "deployer": COMMIT}
    assert set(saved["data"]["deployments"]) == {"dashboard", "deployer"}


def test_an_uncertain_attempt_reuses_a_matching_provider_deployment(tmp_path):
    harness = Harness(tmp_path, states=READY)
    harness.api.rows[PROJECTS["dashboard"]] = [{
        "uid": "dpl-adopted", "url": "adopted.vercel.app", "readyState": "READY",
        "meta": {"factoryCommit": COMMIT},
    }]
    harness.api.states["dpl-adopted"] = {
        "id": "dpl-adopted", "url": "adopted.vercel.app", "readyState": "READY",
    }
    harness.snapshots.save_success(DATASET, SCOPE, {
        "commit": COMMIT,
        "deployments": {},
        "deployment_commits": {},
        "complete": False,
        "submitted_at": "2026-12-19T00:00:00+00:00",
        "target_kinds": ["dashboard", "deployer"],
        "submission_attempts": {
            "dashboard": {
                "commit": COMMIT, "project_id": PROJECTS["dashboard"],
                "state": "uncertain", "error": "timeout",
            },
        },
    }, "2026-12-19T00:00:00+00:00")

    saved = harness.service.deploy(COMMIT)

    assert harness.source.calls == [(COMMIT, PROJECTS["deployer"])]
    assert saved["data"]["deployments"]["dashboard"]["id"] == "dpl-adopted"
    assert saved["data"]["deployments"]["dashboard"]["url"] == "https://adopted.vercel.app"
    assert saved["data"]["deployment_commits"] == {"dashboard": COMMIT, "deployer": COMMIT}
    assert saved["data"]["submission_attempts"] == {}
    assert harness.service.refresh()["data"]["complete"] is True


def test_a_failed_partial_release_preserves_the_unchanged_dashboard_record(tmp_path):
    harness = Harness(tmp_path, states=READY, health=FakeHealth(dashboard=OTHER, deployer=COMMIT))
    harness.service.deploy(OTHER)
    failure = VercelError("The Vercel CLI timed out after 900s; the deployment outcome is uncertain.", status=504)
    harness.source.errors[PROJECTS["deployer"]] = failure

    with pytest.raises(VercelError) as error:
        harness.service.deploy(COMMIT, kinds=["deployer"])

    assert error.value is failure
    data = harness.service.status()["data"]
    assert data["commit"] == COMMIT
    assert data["target_kinds"] == ["deployer"]
    assert set(data["deployments"]) == {"dashboard"}
    assert data["deployments"]["dashboard"]["id"] == "dpl-prj-dashboard"
    assert data["deployment_commits"] == {"dashboard": OTHER}
    assert data["submission_attempts"]["deployer"]["state"] == "uncertain"
    assert data["submission_attempts"]["deployer"]["commit"] == COMMIT

    with pytest.raises(VercelError) as blocked:
        harness.service.deploy(COMMIT, kinds=["deployer"])
    assert blocked.value.status == 409

    recovered = harness.service.deploy(COMMIT, kinds=["deployer"], recover=True)
    assert recovered["data"]["deployment_commits"] == {"dashboard": OTHER, "deployer": COMMIT}
    assert harness.source.calls == [
        (OTHER, PROJECTS["dashboard"]), (OTHER, PROJECTS["deployer"]),
        (COMMIT, PROJECTS["deployer"]), (COMMIT, PROJECTS["deployer"]),
    ]
    refreshed = harness.service.refresh()
    assert refreshed["data"]["complete"] is True
    assert refreshed["data"]["deployments"]["dashboard"]["health_commit"] == OTHER
    assert refreshed["data"]["deployments"]["deployer"]["health_commit"] == COMMIT


def test_clear_absent_recovers_an_uncertain_attempt_when_vercel_lists_no_deployment(tmp_path):
    failure = VercelError("No source archive was uploaded; the release stopped before Vercel.", status=409)
    harness = Harness(tmp_path, states=READY, source_errors={PROJECTS["deployer"]: failure})
    with pytest.raises(VercelError):
        harness.service.deploy(COMMIT)
    assert harness.service.status()["data"]["submission_attempts"]["deployer"]["state"] == "uncertain"

    marker = {"deployer": "d" * 64}
    recovered = harness.service.deploy(COMMIT, clear_absent=True, input_fingerprints=marker)

    assert harness.source.calls == [
        (COMMIT, PROJECTS["dashboard"]), (COMMIT, PROJECTS["deployer"]), (COMMIT, PROJECTS["deployer"]),
    ]
    assert recovered["data"]["submission_attempts"] == {}
    assert recovered["data"]["input_fingerprints"]["deployer"] == marker["deployer"]
    assert set(recovered["data"]["deployments"]) == {"dashboard", "deployer"}


def test_clear_absent_adopts_a_matching_vercel_deployment_instead_of_resubmitting(tmp_path):
    harness = Harness(tmp_path, states=READY)
    harness.api.rows[PROJECTS["deployer"]] = [{
        "uid": "dpl-adopted-deployer", "url": "adopted-deployer.vercel.app", "readyState": "READY",
        "meta": {"factoryCommit": COMMIT},
    }]
    harness.api.states["dpl-adopted-deployer"] = {
        "id": "dpl-adopted-deployer", "url": "adopted-deployer.vercel.app", "readyState": "READY",
    }
    harness.snapshots.save_success(DATASET, SCOPE, {
        "commit": COMMIT,
        "deployments": {},
        "deployment_commits": {},
        "complete": False,
        "submitted_at": "2026-12-25T00:00:00+00:00",
        "target_kinds": ["deployer"],
        "submission_attempts": {
            "deployer": {"commit": COMMIT, "project_id": PROJECTS["deployer"], "state": "uncertain", "error": "timeout"},
        },
    }, "2026-12-25T00:00:00+00:00")

    saved = harness.service.deploy(COMMIT, kinds=["deployer"], clear_absent=True)

    assert harness.source.calls == []
    assert saved["data"]["deployments"]["deployer"]["id"] == "dpl-adopted-deployer"
    assert saved["data"]["submission_attempts"] == {}


def test_clear_absent_still_refuses_when_vercel_lists_a_deployment_for_the_earlier_attempt(tmp_path):
    harness = Harness(tmp_path, states=READY)
    harness.api.rows[PROJECTS["deployer"]] = [{
        "uid": "dpl-earlier", "url": "earlier.vercel.app", "readyState": "READY",
        "meta": {"factoryCommit": OTHER},
    }]
    harness.snapshots.save_success(DATASET, SCOPE, {
        "commit": OTHER,
        "deployments": {},
        "deployment_commits": {},
        "complete": False,
        "submitted_at": "2026-12-25T00:00:00+00:00",
        "target_kinds": ["deployer"],
        "submission_attempts": {
            "deployer": {"commit": OTHER, "project_id": PROJECTS["deployer"], "state": "uncertain", "error": "timeout"},
        },
    }, "2026-12-25T00:00:00+00:00")

    with pytest.raises(VercelError) as blocked:
        harness.service.deploy(COMMIT, clear_absent=True)

    assert blocked.value.status == 409
    assert "explicit recovery" in str(blocked.value)
    assert harness.source.calls == []
