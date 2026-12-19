"""`projects verify`: every failure after the gate (deploy, health, moved head, write) leaves the manifest unchanged."""

from __future__ import annotations

import pytest
from projects_support import SHA
from sandbox.config_store import ConfigStoreHTTPError
from sandbox.projects._github import ProjectGitHubError, RemoteProjectRevision
from sandbox.projects._health import HealthError
from sandbox.projects._verify import verify_project
from sandbox.projects._verify_cli import check_deploy_environment
from sandbox.projects._verify_report import render_report
from verify_support import (
    MANIFEST_PATH, NEW_SHA, OWNER, REPO, TOKEN, FailingStore, FakeDeploy, FakeHead, FakeHealth, Harness,
)


def run(harness: Harness, features=()):
    return verify_project(OWNER, REPO, list(features), deps=harness.deps)


def allow_deploy_preflight(monkeypatch):
    monkeypatch.setattr("sandbox.projects._verify_cli.resolve_factory_credentials", lambda **kwargs: None)
    monkeypatch.setattr("sandbox.projects._verify_cli.resolve_vps_ssh_config", lambda **kwargs: object())
    monkeypatch.setattr("sandbox.projects._verify_cli.resolve_apps_base_domain", lambda **kwargs: "apps.example.test")
    monkeypatch.setattr("sandbox.projects._verify_cli.host_key.ensure_known_hosts", lambda config: None)


def test_a_failed_deploy_leaves_the_manifest_unchanged_and_hides_secrets(tmp_path):
    deploy = FakeDeploy(RuntimeError(f"Docker build failed; push to https://x-access-token:{TOKEN}@github.com/o/r"))
    harness = Harness(tmp_path, deploy=deploy)
    report = run(harness)
    assert (report.failed_stage, report.exit_code) == ("deploy", 1)
    assert harness.manifest_unchanged() and harness.health.urls == []
    assert "Docker build failed" in report.message and TOKEN not in render_report(report)


def test_missing_staging_key_in_deploy_path_blocks_verify_and_recording(tmp_path):
    deploy = FakeDeploy(RuntimeError(
        "Cannot deploy my-app without its Staging Credentials: "
        "Staging Key is missing. Configure staging_age_private_key or STAGING_AGE_PRIVATE_KEY."
    ))
    harness = Harness(tmp_path, deploy=deploy)
    report = run(harness)
    assert report.failed_stage == "deploy"
    assert "STAGING_AGE_PRIVATE_KEY" in report.message
    assert harness.manifest_unchanged() and harness.health.urls == []


@pytest.mark.parametrize("body, reason", [
    ({"status": "degraded", "checks": {"database": "unavailable"}}, "checks.database is 'unavailable'"),
    ({"status": "ok", "checks": {}}, "reports no checks.database"),
    ({"status": "ok"}, "reports no checks.database"),
    ({"status": "ok", "checks": {"database": True}}, "checks.database is 'True'"),
])
def test_a_resource_check_that_is_not_ok_blocks_recording(tmp_path, body, reason):
    harness = Harness(tmp_path, health=FakeHealth(body))
    report = run(harness, ["database"])
    assert report.failed_stage == "health" and reason in report.features[0].detail
    assert harness.manifest_unchanged()
    assert len(harness.health.urls) == 12 and len(harness.health.sleeps) == 11  # a short grace period, then it gives up


def test_a_health_route_that_cannot_be_read_blocks_recording(tmp_path):
    harness = Harness(tmp_path, health=FakeHealth(HealthError("HTTP 502 from /api/health")))
    report = run(harness, ["database"])
    assert report.failed_stage == "health" and "HTTP 502" in report.features[0].detail
    assert harness.manifest_unchanged()


def test_a_just_started_app_gets_a_few_attempts(tmp_path):
    bad = {"status": "degraded", "checks": {"database": "unavailable"}}
    good = {"status": "ok", "checks": {"database": "ok"}}
    harness = Harness(tmp_path, health=FakeHealth(HealthError("refused"), bad, good))
    assert run(harness, ["database"]).exit_code == 0 and len(harness.health.urls) == 3


def test_a_moved_default_branch_before_the_deploy_stops_without_deploying(tmp_path):
    harness = Harness(tmp_path, head=FakeHead(RemoteProjectRevision("main", SHA), RemoteProjectRevision("main", NEW_SHA)))
    report = run(harness)
    assert report.failed_stage == "deploy" and f"moved from {SHA[:12]} to {NEW_SHA[:12]}" in report.message
    assert harness.deploy.requests == [] and harness.manifest_unchanged()


def test_a_head_that_moves_after_the_health_read_is_never_recorded_and_leaves_no_receipt(tmp_path):
    head = FakeHead(*[RemoteProjectRevision("main", SHA)] * 2, RemoteProjectRevision("main", NEW_SHA))
    harness = Harness(tmp_path, head=head)
    report = run(harness)
    assert report.failed_stage == "record" and "run verify again" in report.message
    assert harness.manifest_unchanged() and report.receipts == () and not harness.receipts.directory.exists()


def test_a_renamed_default_branch_counts_as_moved(tmp_path):
    head = FakeHead(*[RemoteProjectRevision("main", SHA)] * 2, RemoteProjectRevision("trunk", SHA))
    harness = Harness(tmp_path, head=head)
    assert run(harness).failed_stage == "record" and harness.manifest_unchanged()


def test_losing_github_while_rechecking_the_head_blocks_recording(tmp_path):
    class Flaky(FakeHead):
        def __call__(self):
            if self.calls >= 2:
                raise ProjectGitHubError("GitHub request failed: URLError")
            return super().__call__()

    harness = Harness(tmp_path, head=Flaky())
    report = run(harness)
    assert report.failed_stage == "record" and "Cannot confirm the default branch" in report.message
    assert harness.manifest_unchanged()


def test_a_repository_with_no_default_branch_commit_is_not_verified(tmp_path):
    harness = Harness(tmp_path, head=FakeHead(RemoteProjectRevision("main", None)))
    report = run(harness)
    assert report.failed_stage == "preflight" and harness.project.fetched == [] and harness.manifest_unchanged()


def test_only_the_default_branch_head_is_ever_checked_out_and_deployed(tmp_path):
    from sandbox.projects._verify_cli import add_verify_parser
    import argparse

    commands = argparse.ArgumentParser().add_subparsers()
    add_verify_parser(commands)
    options = {option for action in commands.choices["verify"]._actions for option in action.option_strings}
    assert not {"--branch", "--commit", "--ref", "-b"} & options
    harness = Harness(tmp_path, head=FakeHead(RemoteProjectRevision("trunk", SHA)))
    run(harness)
    assert harness.project.fetched == [SHA] and [r.branch for r in harness.deploy.requests] == ["trunk"]


def test_a_connection_that_does_not_exist_is_refused_before_anything_runs(tmp_path):
    harness = Harness(tmp_path)
    harness.deps.manifests.store.files.clear()
    report = run(harness)
    assert report.failed_stage == "preflight" and "projects connect" in report.message
    assert harness.project.fetched == [] and harness.deploy.requests == []


def test_a_failed_manifest_write_saves_a_retry_receipt_per_feature_and_changes_nothing(tmp_path):
    harness = Harness(tmp_path, store=FailingStore())
    harness.store.fail_writes = True
    harness.before, harness.writes_before = harness.manifest_bytes(), len(harness.store.writes)
    report = run(harness)
    assert (report.failed_stage, report.exit_code) == ("record", 2)
    assert harness.manifest_unchanged()
    assert [f.status for f in report.features] == ["pending retry", "pending retry"]
    text = render_report(report)
    assert all(f"modal-sandbox projects retry {rid}" in text for rid in report.receipts) and len(report.receipts) == 2
    assert text.splitlines()[-2].strip().startswith("web") and text.splitlines()[-1].strip().startswith("database")
    loaded = [harness.receipts.load(rid) for rid in report.receipts]
    assert {r.feature_id for r in loaded} == {"web", "database"}
    assert all((r.owner, r.repo, r.project_commit, r.default_branch) == (OWNER, REPO, SHA, "main") for r in loaded)
    assert {r.feature_id: r.entry for r in loaded}["database"] == {"version": "1.0.0", "verified_commit": SHA}
    # The receipts are usable by `projects retry`: applying them records exactly what verify found.
    harness.store.fail_writes = False
    for receipt in loaded:
        harness.manifests.apply_receipt(receipt.repo, receipt.feature_id, receipt.entry, receipt.expected_feature)
    assert set(harness.recorded()) == {"web", "database"}


def test_a_store_http_error_message_is_scrubbed_in_the_output(tmp_path):
    harness = Harness(tmp_path)
    harness.store.fail_writes = ConfigStoreHTTPError(500, {"message": f"bad credentials {TOKEN}"}, MANIFEST_PATH)
    report = run(harness)
    assert report.exit_code == 2 and TOKEN not in render_report(report) and harness.manifest_unchanged()


def test_an_unsaveable_receipt_is_reported_and_the_manifest_is_still_unchanged(tmp_path):
    harness = Harness(tmp_path)
    harness.store.fail_writes = True
    harness.deps.receipts.directory = tmp_path / "file-not-dir"
    (tmp_path / "file-not-dir").write_text("x")
    report = run(harness)
    assert report.failed_stage == "record" and report.receipts == () and "could not be saved" in report.message
    assert harness.manifest_unchanged() and report.exit_code == 1


def test_a_concurrent_change_to_a_requested_feature_is_a_conflict_not_an_overwrite(tmp_path):
    other = {"version": "1.0.0", "verified_commit": "d" * 40}
    harness = Harness(tmp_path)
    harness.deploy.on_deploy = lambda: harness.manifests.set_feature(REPO, "database", other)
    report = run(harness)
    assert report.failed_stage == "record" and "changed concurrently" in report.message and report.receipts == ()
    assert harness.recorded() == {"database": other}  # the other writer's entry is intact, and web was not added
    assert "web" not in harness.recorded()


def test_a_concurrent_change_to_another_feature_is_merged(tmp_path):
    other = {"version": "1.0.0", "verified_commit": "d" * 40}
    harness = Harness(tmp_path)
    harness.deploy.on_deploy = lambda: harness.manifests.set_feature(REPO, "styling", other)
    assert run(harness).exit_code == 0
    assert set(harness.recorded()) == {"styling", "web", "database"}


def test_verify_refuses_inside_a_project_sandbox_before_any_work(tmp_path):
    def inside_sandbox():
        check_deploy_environment({"SANDBOX_NAME": "my-app-sandbox"}, tmp_path)

    harness = Harness(tmp_path, preflight=inside_sandbox)
    report = run(harness)
    assert report.failed_stage == "preflight" and "Project sandboxes are refused" in report.message
    assert "run verify on the Factory Host or from a factory-repository Development Sandbox through the Factory Host" in report.message
    assert harness.project.fetched == [] and harness.head.calls == 0 and harness.manifest_unchanged()


def test_verify_allows_a_factory_repository_sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr("sandbox.projects._verify_cli.resolve_factory_credentials", lambda **kwargs: None)
    monkeypatch.setattr("sandbox.projects._verify_cli.resolve_vps_ssh_config", lambda **kwargs: object())
    monkeypatch.setattr("sandbox.projects._verify_cli.resolve_apps_base_domain", lambda **kwargs: "apps.example.test")
    monkeypatch.setattr("sandbox.projects._verify_cli.host_key.ensure_known_hosts", lambda config: None)
    harness = Harness(tmp_path, preflight=lambda: check_deploy_environment(
        {"SANDBOX_NAME": "factory-sandbox", "FACTORY_REPOSITORY_SANDBOX": "1"}, tmp_path))
    assert run(harness).exit_code == 0


def test_missing_deploy_credentials_fail_early_with_a_clear_message(tmp_path, monkeypatch):
    for name in ("FACTORY_HOST_SSH_HOST", "FACTORY_HOST_SSH_KEY", "FACTORY_HOST_SSH_PRIVATE_KEY", "APPS_BASE_DOMAIN",
                 "SANDBOX_NAME", "RESOURCE_PLANE_SSH_HOST", "RESOURCE_PLANE_SSH_KEY", "RESOURCE_PLANE_SSH_PRIVATE_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("sandbox.projects._verify_cli.resolve_factory_credentials", lambda **kwargs: None)
    harness = Harness(tmp_path, preflight=lambda: check_deploy_environment({}, tmp_path))
    report = run(harness)
    assert report.failed_stage == "preflight" and "needs the Factory Host's deploy credentials" in report.message
    assert "FACTORY_HOST_SSH_HOST" in report.message
    assert harness.project.fetched == [] and harness.head.calls == 0 and harness.deploy.requests == []
    assert harness.manifest_unchanged()


def test_staging_key_error_fails_verify_preflight_before_checkout(tmp_path, monkeypatch):
    from sandbox.staging_env import StagingEnvError

    allow_deploy_preflight(monkeypatch)
    reads = []

    def staging_reader(*args):
        reads.append(args)
        raise StagingEnvError("staging.env could not be read with this Staging Key")

    harness = Harness(tmp_path, preflight=lambda: check_deploy_environment(
        {}, tmp_path, owner=OWNER, repo=REPO, token=TOKEN,
        staging_reader=staging_reader,
    ))
    report = run(harness)
    assert report.failed_stage == "preflight" and "could not be read with this Staging Key" in report.message
    from sandbox.projects._remote_store import RemoteProjectRecordStore

    assert len(reads) == 1 and isinstance(reads[0][0], RemoteProjectRecordStore)
    assert reads[0][1] == REPO
    assert harness.project.fetched == [] and harness.head.calls == 0 and harness.deploy.requests == []


def test_missing_staging_file_passes_verify_preflight(tmp_path, monkeypatch):
    from sandbox.staging_env import StagingEnv

    allow_deploy_preflight(monkeypatch)
    reads = []

    def staging_reader(*args):
        reads.append(args)
        return StagingEnv({}, None)

    harness = Harness(tmp_path, preflight=lambda: check_deploy_environment(
        {}, tmp_path, owner=OWNER, repo=REPO, token=TOKEN,
        staging_reader=staging_reader,
    ))
    assert run(harness).exit_code == 0
    assert len(reads) == 1 and reads[0][1] == REPO
    assert harness.project.fetched and harness.deploy.requests


def test_a_manifest_that_keeps_changing_saves_receipts_and_changes_nothing(tmp_path):
    harness = Harness(tmp_path)
    harness.store.fail_writes = ConfigStoreHTTPError(409, {"message": "sha mismatch"}, MANIFEST_PATH)
    report = run(harness)
    assert (report.failed_stage, report.exit_code, len(report.receipts)) == ("record", 2, 2)
    assert "kept changing" in report.message
    assert harness.manifest_unchanged()


def test_a_project_without_auth_is_told_its_staging_environment_is_public(tmp_path):
    harness = Harness(tmp_path)
    run(harness)
    assert any("publicly reachable" in line for line in harness.said)
