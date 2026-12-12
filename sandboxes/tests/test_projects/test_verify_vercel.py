"""`projects verify` on a Vercel-hosted project records features without a Factory Host deploy."""

from __future__ import annotations

from dataclasses import replace

from projects_support import SHA
from sandbox.projects._status import vercel_deployment_section
from sandbox.projects._verify import verify_project
from sandbox.vercel import VercelHostingStore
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
    assert section is not None and section.state == "known"
    assert section.facts["provider"] == "vercel"
    assert "Deploy on request" in section.lines[-1]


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
