"""`projects verify`: the success paths, the gate and payload failures, and which features are recorded."""

from __future__ import annotations

import pytest
from projects_support import SHA
from sandbox.projects._gate import CommandResult
from sandbox.projects._verify import verify_project
from sandbox.projects._verify_report import render_report
from verify_support import (
    APP_URL, MANIFEST_PATH, OWNER, REPO, TOKEN, FakeDeploy, FakeHealth, FakeRunner, Harness, project_files, release_url,
)


def run(harness: Harness, features=()):
    return verify_project(OWNER, REPO, list(features), deps=harness.deps)


def test_success_records_each_installed_feature_with_the_installed_version_and_the_verified_commit(tmp_path):
    # web is installed at 1.0.0 although the registry has 1.1.0: the project's own version is what is recorded.
    harness = Harness(
        tmp_path, files=project_files(versions={"web": "1.0.0"}), runner=FakeRunner(versions={"web": "1.0.0"}),
        existing={"styling": {"version": "1.0.0", "verified_commit": "c" * 40}},
    )
    report = run(harness)
    assert report.exit_code == 0 and report.failed_stage is None
    assert harness.recorded() == {
        "styling": {"version": "1.0.0", "verified_commit": "c" * 40},
        "web": {"version": "1.0.0", "verified_commit": SHA},
        "database": {"version": "1.0.0", "verified_commit": SHA},
    }
    assert [(f.feature_id, f.status) for f in report.features] == [("web", "recorded"), ("database", "recorded")]
    assert harness.project.fetched == [SHA]
    assert harness.runner.commands == [
        "pnpm --version", "pnpm install --frozen-lockfile", "pnpm run typecheck", "pnpm run build",
    ]
    assert [(r.repo, r.branch) for r in harness.deploy.requests] == [(f"{OWNER}/{REPO}", "main")]
    assert harness.deploy.requests[0].commit == SHA, "deploy-app receives the commit the gate checked"
    assert harness.health.urls == [f"{APP_URL}/api/health"]


def test_the_output_ends_with_a_per_feature_result(tmp_path):
    harness = Harness(tmp_path)
    text = render_report(run(harness))
    assert text.splitlines()[-2:] == ["  web              RECORDED         1.1.0", "  database         RECORDED         1.0.0"]
    assert "Per-feature result:" in text and "Staging Environment: " + APP_URL in text


def test_only_the_requested_features_are_recorded(tmp_path):
    harness = Harness(tmp_path)
    report = run(harness, ["database"])
    assert report.exit_code == 0
    assert list(harness.recorded()) == ["database"]


def test_a_feature_that_is_already_recorded_unchanged_is_reported_and_not_rewritten(tmp_path):
    entry = {"version": "1.0.0", "verified_commit": SHA}
    harness = Harness(tmp_path, existing={"database": entry})
    writes = len(harness.store.writes)
    report = run(harness, ["database"])
    assert [f.status for f in report.features] == ["already recorded"]
    assert len(harness.store.writes) == writes


def test_a_degraded_status_from_an_unrelated_check_does_not_block(tmp_path):
    body = {"status": "degraded", "checks": {"database": "ok", "mailer": "unavailable"}}
    harness = Harness(tmp_path, health=FakeHealth(body))
    assert run(harness, ["database"]).exit_code == 0
    assert "database" in harness.recorded()


def test_the_required_check_for_object_storage_is_checks_storage(tmp_path):
    files = project_files(features=("web", "object-storage"))
    runner = FakeRunner(features=("web", "object-storage"))
    ok = Harness(tmp_path / "a", files=files, runner=runner, health=FakeHealth({"status": "ok", "checks": {"storage": "ok"}}))
    assert run(ok, ["object-storage"]).exit_code == 0
    bad = Harness(tmp_path / "b", files=files, runner=FakeRunner(features=("web", "object-storage")),
                  health=FakeHealth({"status": "degraded", "checks": {"database": "ok", "storage": "unavailable"}}))
    report = run(bad, ["object-storage"])
    assert report.failed_stage == "health" and bad.manifest_unchanged()
    assert "checks.storage is 'unavailable'" in report.features[0].detail


def test_the_gate_runs_without_the_operators_credentials_and_in_a_scratch_checkout(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    monkeypatch.setenv("FACTORY_HOST_SSH_KEY", "/keys/id")
    monkeypatch.setenv("RESOURCE_PLANE_SSH_KEY", "/legacy/keys/id")
    monkeypatch.setenv("AGE_PRIVATE_KEY", "AGE-SECRET-KEY-1")
    harness = Harness(tmp_path)
    run(harness)
    for _, cwd, env in harness.runner.calls:
        assert not {"GH_TOKEN", "FACTORY_HOST_SSH_KEY", "RESOURCE_PLANE_SSH_KEY", "AGE_PRIVATE_KEY"} & env.keys()
        assert env["HOME"] != str(__import__("pathlib").Path.home()) and env["CI"] == "1"
        assert str(cwd).startswith("/") and "factory-verify-" in str(cwd)


def test_npm_projects_install_with_npm_ci(tmp_path):
    harness = Harness(tmp_path, files=project_files(lockfile="package-lock.json"), runner=FakeRunner(version="11.4.0"))
    assert run(harness).exit_code == 0
    assert harness.runner.commands[:2] == ["npm --version", "npm ci"]


@pytest.mark.parametrize("failing", ["install", "typecheck", "build"])
def test_a_failing_gate_step_blocks_recording_and_never_deploys(tmp_path, failing):
    command = {"install": "pnpm install --frozen-lockfile", "typecheck": "pnpm run typecheck", "build": "pnpm run build"}[failing]
    runner = FakeRunner(results={command: CommandResult(1, f"boom in {failing} {TOKEN}")})
    harness = Harness(tmp_path, runner=runner)
    report = run(harness)
    assert (report.failed_stage, report.exit_code) == ("gate", 1)
    assert harness.manifest_unchanged() and harness.deploy.requests == []
    assert TOKEN not in render_report(report) and f"boom in {failing}" in report.message
    assert all(f.status == "not recorded" for f in report.features)


def test_a_pnpm_install_failure_says_a_pnpm_10_lockfile_cannot_reinstall_url_tarballs(tmp_path):
    runner = FakeRunner(results={"pnpm install --frozen-lockfile": CommandResult(1, "ERR_PNPM_FETCH_404")})
    report = run(Harness(tmp_path, runner=runner))
    assert "pnpm 10 or older cannot reinstall the factory's URL tarballs" in report.message


@pytest.mark.parametrize("manager, version", [("pnpm-lock.yaml", "10.31.0"), ("package-lock.json", "10.9.2")])
def test_an_old_package_manager_is_refused_before_installing(tmp_path, manager, version):
    harness = Harness(tmp_path, files=project_files(lockfile=manager), runner=FakeRunner(version=version))
    report = run(harness)
    assert report.failed_stage == "gate" and "too old" in report.message
    assert len(harness.runner.calls) == 1 and harness.manifest_unchanged()


@pytest.mark.parametrize("lockfiles, expected", [
    ({}, "no pnpm-lock.yaml or package-lock.json"),
    ({"yarn.lock": ""}, "Yarn"),
    ({"pnpm-lock.yaml": "", "package-lock.json": "{}"}, "several lockfiles"),
])
def test_a_project_without_one_supported_lockfile_is_refused(tmp_path, lockfiles, expected):
    files = {k: v for k, v in project_files().items() if k != "pnpm-lock.yaml"} | lockfiles
    harness = Harness(tmp_path, files=files)
    report = run(harness)
    assert report.failed_stage == "gate" and expected in report.message
    assert harness.runner.calls == [] and harness.manifest_unchanged()


@pytest.mark.parametrize("missing", ["typecheck", "build"])
def test_a_project_without_a_typecheck_or_build_script_cannot_pass_the_gate(tmp_path, missing):
    scripts = {"typecheck": "tsc", "build": "next build", "test": "vitest"}
    scripts.pop(missing)
    harness = Harness(tmp_path, files=project_files(scripts=scripts))
    report = run(harness)
    assert report.failed_stage == "gate" and f"no `{missing}` script" in report.message
    assert harness.manifest_unchanged() and harness.deploy.requests == []


def test_project_tests_are_not_run_and_do_not_appear_in_the_report(tmp_path):
    runner = FakeRunner(results={"pnpm run test": CommandResult(1, "tests must not run")})
    harness = Harness(tmp_path, runner=runner)
    report = run(harness)
    assert report.exit_code == 0
    assert "pnpm run test" not in harness.runner.commands
    assert all(step.name != "tests" for step in report.steps)
    assert "tests must not run" not in render_report(report)


def test_a_payload_mismatch_refuses_to_record_and_never_deploys(tmp_path):
    harness = Harness(tmp_path, files=project_files(drift=("database",)))
    report = run(harness)
    assert report.failed_stage == "payload" and "apps/web/drizzle.config.ts (not-factory)" in report.message and "--overwrite <path>" in report.message
    assert harness.manifest_unchanged() and harness.deploy.requests == []
    assert "pnpm run typecheck" not in harness.runner.commands


def test_a_missing_payload_file_is_a_mismatch_too(tmp_path):
    files = project_files()
    del files["Dockerfile"]
    harness = Harness(tmp_path, files=files)
    report = run(harness)
    assert report.failed_stage == "payload" and "Dockerfile (missing)" in report.message and harness.manifest_unchanged()


def test_a_declared_package_that_did_not_install_is_a_payload_stage_error(tmp_path):
    harness = Harness(tmp_path, runner=FakeRunner(features=("web",)))
    report = run(harness)
    assert report.failed_stage == "payload" and "declared in ./package.json but not installed" in report.message
    assert harness.manifest_unchanged()


@pytest.mark.parametrize("requested, expected", [
    (["styling"], "not a factory feature"),
    (["mobile"], "presence markers"),
    (["object-storage"], "object-storage not installed"),
])
def test_a_request_that_cannot_be_verified_is_refused(tmp_path, requested, expected):
    harness = Harness(tmp_path)
    report = run(harness, requested)
    assert report.failed_stage in {"request", "features"} and expected in report.message
    assert harness.manifest_unchanged() and harness.deploy.requests == []


MOBILE_FILES = {"apps/mobile/app.json": "{}\n", "apps/mobile/package.json": "{}\n"}


def test_a_recorded_package_less_feature_is_reverified_from_its_markers(tmp_path):
    harness = Harness(
        tmp_path,
        files=project_files() | MOBILE_FILES,
        existing={"mobile": {"version": "1.0.0", "verified_commit": "c" * 40}},
    )
    report = run(harness)
    assert report.exit_code == 0 and report.failed_stage is None
    assert harness.recorded()["mobile"] == {"version": "1.0.0", "verified_commit": SHA}
    assert ("mobile", "recorded") in [(f.feature_id, f.status) for f in report.features]


def test_a_package_less_feature_requested_for_the_first_time_records_the_registry_version(tmp_path):
    harness = Harness(tmp_path, files=project_files() | MOBILE_FILES)
    report = run(harness, ["mobile"])
    assert report.exit_code == 0
    assert harness.recorded() == {"mobile": {"version": "1.0.0", "verified_commit": SHA}}


def test_a_recorded_package_less_feature_with_missing_markers_fails_without_recording(tmp_path):
    harness = Harness(tmp_path, existing={"mobile": {"version": "1.0.0", "verified_commit": "c" * 40}})
    report = run(harness)
    assert report.failed_stage == "features" and "apps/mobile/app.json" in report.message
    assert harness.manifest_unchanged() and harness.deploy.requests == []


def test_a_deploy_that_reports_a_different_commit_is_not_recorded(tmp_path):
    harness = Harness(tmp_path, deploy=FakeDeploy(commit="c" * 40))
    report = run(harness)
    assert report.failed_stage == "deploy" and "not the verified commit" in report.message
    assert harness.manifest_unchanged()


def test_nothing_is_verified_for_a_project_with_no_factory_packages(tmp_path):
    files = {"package.json": project_files()["package.json"].replace("@repo/", "@other/"), "pnpm-lock.yaml": ""}
    harness = Harness(tmp_path, files=files, runner=FakeRunner(features=()))
    report = run(harness)
    assert report.failed_stage == "features" and "nothing to record" in report.message
    assert harness.manifest_unchanged() and harness.deploy.requests == []


def test_an_installed_version_newer_than_the_registry_is_not_one_it_knows(tmp_path):
    files = project_files(versions={"database": "1.4.0"})
    harness = Harness(tmp_path, files=files, runner=FakeRunner(versions={"database": "1.4.0"}))
    report = run(harness)
    assert report.failed_stage == "features" and "newer than the registry's 1.0.0" in report.message
    assert harness.manifest_unchanged()


def test_a_dependency_that_is_not_the_registrys_release_url_is_refused(tmp_path):
    files = project_files(specs={"database": "file:../local-db"})
    harness = Harness(tmp_path, files=files)
    report = run(harness)
    assert report.failed_stage == "features" and release_url("database", "1.0.0") in report.message
    assert harness.manifest_unchanged() and harness.deploy.requests == []
    assert MANIFEST_PATH in harness.store.files
