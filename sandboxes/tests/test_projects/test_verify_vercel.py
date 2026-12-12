"""`projects verify` on a Vercel-hosted project records features without a Factory Host deploy."""

from __future__ import annotations

from dataclasses import replace

import pytest

from projects_support import SHA
from sandbox.projects._status import build_status, optional_payload, vercel_deployment_section
from sandbox.projects._verify import verify_project
from sandbox.vercel import VercelHostingStore
from sandbox.vercel._github import FACTORY_IMAGE_WORKFLOW
from verify_support import OWNER, REPO, FailingStore, Harness


class Records(FailingStore):
    def upsert(self, path, content, message):
        current = self.read(path)
        return self.write(path, content, message, expected_sha=current.sha if current else None)

    def delete(self, path, expected_sha, message):
        current = self.read(path)
        if current is None or current.sha != expected_sha:
            raise ValueError("changed")
        del self.files[path]


def test_vercel_hosting_skips_the_host_deploy_and_health_but_still_records(tmp_path):
    harness = Harness(tmp_path)
    report = verify_project(OWNER, REPO, [], deps=replace(harness.deps, vercel_hosting=lambda: True))

    assert report.exit_code == 0 and report.failed_stage is None
    assert harness.deploy.requests == []
    assert harness.health.urls == []
    assert ("deploy", "skipped") in [(step.name, step.status) for step in report.steps]
    assert ("health", "skipped") in [(step.name, step.status) for step in report.steps]
    assert harness.recorded()["web"]["verified_commit"] == SHA
    assert any("Vercel hosting" in line for line in harness.said)


def test_a_removed_optional_payload_file_does_not_fail_the_gate(tmp_path):
    harness = Harness(tmp_path)
    harness.project.files.pop("Dockerfile")
    deps = replace(harness.deps, vercel_hosting=lambda: True, optional_payload=("Dockerfile",))
    report = verify_project(OWNER, REPO, [], deps=deps)
    assert report.exit_code == 0
    assert ("deploy", "skipped") in [(step.name, step.status) for step in report.steps]


def test_host_status_names_vercel_hosting_instead_of_a_factory_host_app(tmp_path):
    harness = Harness(tmp_path, store=Records())
    VercelHostingStore(harness.store).write(REPO, {
        "project_id": "prj_1", "project_name": "my-app", "repo_id": "123", "team_id": None,
        "team_slug": None, "branch": "main", "automatic_deployments": False,
    })
    section = vercel_deployment_section(harness.manifests, REPO)
    assert section is not None and section.state == "unknown"
    assert section.facts["provider"] == "vercel"
    assert "Factory Dashboard" in section.lines[-1]
    assert "Factory Dashboard" in build_status(REPO, [section]).next_action
    assert optional_payload(harness.manifests, REPO) == (FACTORY_IMAGE_WORKFLOW,)


def _linked(tmp_path):
    harness = Harness(tmp_path, store=Records())
    VercelHostingStore(harness.store).write(REPO, {
        "project_id": "prj_1", "project_name": "my-app", "repo_id": "123", "team_id": None,
        "team_slug": None, "branch": "main", "automatic_deployments": False,
    })
    return harness


def _view(state: str, *, error: str | None = None, url: str = "https://my-app.vercel.app"):
    return {
        "linked": True, "warning": None,
        "latest": {"id": "dpl_1", "commit": "b" * 40, "url": url, "state": state,
                   "target": "production", "error": error, "created_at": None, "updated_at": None},
    }


def test_a_ready_vercel_deployment_reports_its_commit_url_and_health(tmp_path):
    harness = _linked(tmp_path)
    section = vercel_deployment_section(
        harness.manifests, REPO, view=_view("READY"), features=("database",),
        fetch=lambda url: {"status": "ok", "checks": {"database": "ok"}},
    )
    assert section is not None and section.state == "known"
    assert section.facts["deployment"]["commit"] == "b" * 40
    assert section.facts["health"]["passed"] is True
    assert "Deployment commit: " + "b" * 12 in section.lines
    assert "Migrations: Vercel does not run the Factory Host migrate service" in "\n".join(section.lines)
    assert "database=ok" in "\n".join(section.lines)
    assert build_status(REPO, [section]).next_action == "No local action is required."


def test_a_ready_vercel_deployment_with_degraded_health_is_degraded(tmp_path):
    harness = _linked(tmp_path)
    section = vercel_deployment_section(
        harness.manifests, REPO, view=_view("READY"), features=("database",),
        fetch=lambda url: {"status": "degraded", "checks": {"database": "unavailable"}},
    )
    assert section is not None and section.state == "degraded"
    assert "database is 'unavailable'" in (section.error or "")
    status = build_status(REPO, [section])
    assert "Factory Dashboard" in status.next_action


@pytest.mark.parametrize("state, expected_state, phrase", [
    ("BUILDING", "pending", "Wait for the Vercel deployment"),
    ("ERROR", "degraded", "Read the Vercel deployment"),
    ("CANCELED", "degraded", "Read the Vercel deployment"),
])
def test_a_vercel_deployment_in_progress_or_failed_is_not_reported_as_deployed(tmp_path, state, expected_state, phrase):
    harness = _linked(tmp_path)
    section = vercel_deployment_section(harness.manifests, REPO, view=_view(state, error="boom"))
    assert section is not None and section.state == expected_state
    assert phrase in build_status(REPO, [section]).next_action


def test_a_linked_project_with_no_deployment_asks_for_a_dashboard_deploy(tmp_path):
    harness = _linked(tmp_path)
    section = vercel_deployment_section(harness.manifests, REPO, view={"linked": True, "latest": None})
    assert section is not None and section.state == "absent"
    assert "Deploy a commit on request from the Factory Dashboard" in build_status(REPO, [section]).next_action



def test_the_hosting_store_round_trips_the_project_record(tmp_path):
    harness = Harness(tmp_path, store=Records())
    hosting = VercelHostingStore(harness.store)
    assert hosting.read(REPO) is None
    hosting.write(REPO, {
        "project_id": "prj_1", "project_name": "my-app", "repo_id": "123", "team_id": None,
        "team_slug": None, "branch": "main", "automatic_deployments": False,
    })
    stored = hosting.read(REPO)
    assert stored["project_id"] == "prj_1"
    assert stored["automatic_deployments"] is False
    assert harness.store.files[f"projects/{REPO}/vercel.yml"].content.startswith(b"schema_version: 1")
    assert hosting.delete(REPO) is True
    assert hosting.read(REPO) is None
