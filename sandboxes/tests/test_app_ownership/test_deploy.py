"""Deploy and down share identity checks and preserve ownership through retries."""

from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from sandbox.app_deploy import AppDeployRequest, deploy_app, teardown_app
from sandbox.app_deploy import _deploy, _image


def test_image_resolver_accepts_image_that_is_ready_immediately(monkeypatch):
    monkeypatch.setattr(_image, "_resolve_commit", lambda *args: "a" * 40)
    monkeypatch.setattr(_image, "_workflow_run", lambda *args: {"status": "completed", "conclusion": "success"})
    monkeypatch.setattr(_image, "_image_exists", lambda *args: True)
    assert _image.resolve_hosted_image("owner", "repo", "main", "token", poll_interval=0, sleep_fn=lambda _: None) == (
        "ghcr.io/owner/repo:" + "a" * 40, "a" * 40
    )


def test_image_resolver_waits_when_image_appears_later(monkeypatch):
    monkeypatch.setattr(_image, "_resolve_commit", lambda *args: "b" * 40)
    monkeypatch.setattr(_image, "_workflow_run", lambda *args: {"status": "completed", "conclusion": "success"})
    checks = iter([False, False, True])
    monkeypatch.setattr(_image, "_image_exists", lambda *args: next(checks))
    logs = []
    image, _ = _image.resolve_hosted_image("owner", "repo", "main", "token", poll_interval=0, sleep_fn=lambda _: None, log=logs.append)
    assert image == "ghcr.io/owner/repo:" + "b" * 40
    assert any("Waiting" in line for line in logs)


def test_image_resolver_reports_failed_ci_run_url(monkeypatch):
    monkeypatch.setattr(_image, "_resolve_commit", lambda *args: "c" * 40)
    monkeypatch.setattr(_image, "_workflow_run", lambda *args: {"status": "completed", "conclusion": "failure", "html_url": "https://github.com/owner/repo/actions/runs/1"})
    monkeypatch.setattr(_image, "_image_exists", lambda *args: False)
    with pytest.raises(RuntimeError, match="https://github.com/owner/repo/actions/runs/1"):
        _image.resolve_hosted_image("owner", "repo", "main", "token")


def test_image_resolver_uses_an_existing_image_even_when_the_run_failed_later(monkeypatch):
    """The retention step runs after the push, so a failed run can still leave a good image."""
    monkeypatch.setattr(_image, "_resolve_commit", lambda *args: "e" * 40)
    monkeypatch.setattr(_image, "_workflow_run", lambda *args: {"status": "completed", "conclusion": "failure", "html_url": "https://github.com/owner/repo/actions/runs/2"})
    monkeypatch.setattr(_image, "_image_exists", lambda *args: True)
    assert _image.resolve_hosted_image("owner", "repo", "main", "token") == ("ghcr.io/owner/repo:" + "e" * 40, "e" * 40)


def test_image_resolver_explains_missing_workflow(monkeypatch):
    monkeypatch.setattr(_image, "_resolve_commit", lambda *args: "d" * 40)
    monkeypatch.setattr(_image, "_workflow_run", lambda *args: None)
    monkeypatch.setattr(_image, "_image_exists", lambda *args: False)
    with pytest.raises(RuntimeError, match="projects sync.*--build-on-host"):
        _image.resolve_hosted_image("owner", "repo", "main", "token")


def test_image_resolver_uses_a_given_commit_without_resolving_the_branch(monkeypatch):
    def fail(*args):
        raise AssertionError("the branch head must not be resolved again")

    monkeypatch.setattr(_image, "_resolve_commit", fail)
    monkeypatch.setattr(_image, "_workflow_run", lambda *args: {"status": "completed", "conclusion": "success"})
    monkeypatch.setattr(_image, "_image_exists", lambda *args: True)
    assert _image.resolve_hosted_image("owner", "repo", "main", "token", commit="F" * 40) == (
        "ghcr.io/owner/repo:" + "f" * 40, "f" * 40
    )


def test_a_hosted_app_commit_must_be_a_full_sha():
    assert AppDeployRequest(repo="owner/repo", commit="A" * 40).commit == "a" * 40
    with pytest.raises(ValueError, match="40-character commit SHA"):
        AppDeployRequest(repo="owner/repo", commit="abc123")


def test_deploy_pins_the_requested_commit(apps, monkeypatch):
    commit = "f" * 40
    seen: dict[str, object] = {}

    def resolve(owner, repo, branch, token, **kwargs):
        seen.update(kwargs)
        return f"ghcr.io/{owner}/{repo}:{commit}", commit

    monkeypatch.setattr(_deploy, "resolve_hosted_image", resolve)
    result = deploy_app(apps.request(apps.project("demo"), repo="test-org/demo", commit=commit), repo_root=apps.factory)
    assert seen["commit"] == commit
    assert result.commit == commit


def test_deploy_redeploy_and_purge_share_the_same_claim(apps):
    local = apps.project("demo")
    (local / "apps/web/drizzle").mkdir(parents=True)
    (local / "apps/web/drizzle/0000.sql").write_text("CREATE TABLE example (id int);")
    first = deploy_app(apps.request(local), repo_root=apps.factory)
    assert first.migrated
    assert apps.ingress.state()["migrations"] == 1
    assert first.url == "https://demo.apps.example.com"
    remote = apps.remote_base / "demo"
    assert "NODE_ENV=production" in (remote / ".env").read_text()
    assert "NODE_ENV=development" in (local / ".env").read_text()
    assert (apps.registry / "demo.json").is_file()
    second = deploy_app(apps.request(local, skip_migrate=True), repo_root=apps.factory)
    assert first.remote_dir == second.remote_dir
    assert not second.migrated
    result = teardown_app(apps.request(local), purge=True, repo_root=apps.factory)
    assert result.purged
    assert not remote.exists()
    assert not (apps.registry / "demo.json").exists()
    assert "demo-web" not in apps.ingress.state()["apps"]
    assert not (apps.ingress.root / "conf/apps/demo.caddy").exists()


@pytest.mark.parametrize("operation", ["deploy", "down"])
def test_names_that_normalize_alike_cannot_claim_existing_runtime(apps, operation):
    first = apps.project("notes_api")
    second = apps.project("notes-api")
    deploy_app(apps.request(first), repo_root=apps.factory)
    original = (apps.remote_base / "notes_api/.env").read_text()
    action = deploy_app if operation == "deploy" else teardown_app
    with pytest.raises(ValueError, match="already owned"):
        action(apps.request(second, subdomain="different"), repo_root=apps.factory)
    assert (apps.remote_base / "notes_api/.env").read_text() == original
    assert not (apps.remote_base / "notes-api").exists()
    assert apps.ingress.state()["apps"]["notes-api-web"]["running"]


def test_two_owners_cannot_claim_the_same_repository_name(apps):
    local = apps.project("demo")
    deploy_app(apps.request(local, repo="first-owner/demo"), repo_root=apps.factory)
    with pytest.raises(ValueError, match="already owned"):
        deploy_app(apps.request(local, repo="other-owner/demo"), repo_root=apps.factory)
    record = json.loads((apps.registry / "demo.json").read_text())
    assert record["owner"] == "first-owner"


def test_partial_deployment_retains_claim_for_safe_retry(apps):
    first = apps.project("notes_api")
    second = apps.project("notes-api")
    apps.ingress.state(fail_app_builds=1)
    with pytest.raises(RuntimeError, match="Docker build failed"):
        deploy_app(apps.request(first, build_on_host=True), repo_root=apps.factory)
    assert (apps.registry / "notes-api.json").is_file()
    with pytest.raises(ValueError, match="already owned"):
        deploy_app(apps.request(second), repo_root=apps.factory)
    result = deploy_app(apps.request(first, build_on_host=True), repo_root=apps.factory)
    assert result.repo_name == "notes_api"


def test_image_deploy_keeps_registry_token_out_of_commands_logs_and_runtime_env(apps, capsys):
    local = apps.project("demo")
    deploy_app(apps.request(local), repo_root=apps.factory)
    output = capsys.readouterr().out
    assert "unused-test-token" not in output
    state = apps.ingress.state()
    assert "unused-test-token" not in json.dumps(state["commands"])
    remote = apps.remote_base / "demo"
    assert "APP_IMAGE=ghcr.io/test-org/demo:" in (remote / ".env").read_text()
    assert not (remote / ".ghcr.env").exists()
    compose = state["commands"]
    assert any(args[-2:] == ["pull", "web"] for args in compose if args[0] == "compose")
    assert any("--no-build" in args for args in compose if args[0] == "compose")


def test_build_on_host_retains_build_without_pull_or_no_build(apps):
    local = apps.project("demo")
    deploy_app(apps.request(local, build_on_host=True), repo_root=apps.factory)
    commands = [args for args in apps.ingress.state()["commands"] if args[0] == "compose"]
    assert any("build" in args for args in commands)
    assert not any("pull" in args or "--no-build" in args for args in commands)


def test_failed_down_cannot_purge_files_or_release_ownership(apps):
    local = apps.project("demo")
    deploy_app(apps.request(local), repo_root=apps.factory)
    apps.ingress.state(fail_app_stops=1)
    with pytest.raises(RuntimeError, match="Failed stopping"):
        teardown_app(apps.request(local), purge=True, repo_root=apps.factory)
    assert (apps.remote_base / "demo/docker-compose.yml").is_file()
    assert (apps.registry / "demo.json").is_file()
    assert (apps.ingress.root / "conf/apps/demo.caddy").is_file()
    teardown_app(apps.request(local), purge=True, repo_root=apps.factory)
    assert not (apps.registry / "demo.json").exists()


def test_failed_route_removal_keeps_files_and_claim_for_retry(apps):
    local = apps.project("demo")
    deploy_app(apps.request(local), repo_root=apps.factory)
    apps.ingress.state(fail_reloads=1)
    with pytest.raises(RuntimeError, match="rolled back"):
        teardown_app(apps.request(local), purge=True, repo_root=apps.factory)
    assert (apps.remote_base / "demo/docker-compose.yml").is_file()
    assert (apps.registry / "demo.json").is_file()
    teardown_app(apps.request(local), purge=True, repo_root=apps.factory)
    assert not (apps.remote_base / "demo").exists()


def test_concurrent_colliding_deployments_allow_one_owner(apps):
    projects = [apps.project("notes_api"), apps.project("notes-api")]

    def deploy(project):
        try:
            return deploy_app(apps.request(project), repo_root=apps.factory)
        except ValueError as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(deploy, projects))
    assert sum(isinstance(result, ValueError) for result in results) == 1
    record = json.loads((apps.registry / "notes-api.json").read_text())
    assert record["remote_dir"] == apps.ingress.state()["apps"]["notes-api-web"]["labels"]["com.docker.compose.project.working_dir"]


def test_github_case_alias_uses_the_existing_directory(apps):
    original = apps.project("Demo")
    alias = apps.project("demo")
    deploy_app(apps.request(original, repo="test-org/Demo"), repo_root=apps.factory)
    result = deploy_app(apps.request(alias, repo="TEST-ORG/demo"), repo_root=apps.factory)
    assert result.remote_dir == str(apps.remote_base / "Demo")
    assert not (apps.remote_base / "demo").exists()
