"""The Clean-Room Run: each stage and the stage it names, the cleanup that always runs, the environment, the `.env`."""

from __future__ import annotations

import os
import signal
from pathlib import Path

import pytest
from clean_room_support import NAME, FakeDocker, FakeLocalHealth, tools
from projects_support import write_tree
from sandbox.projects._clean_room import (
    BUILD_TIMEOUT,
    CleanRoomError,
    require_docker,
    run_clean_room,
)
from sandbox.projects._gate import DOCKER_ENV_KEYS, CommandResult
from sandbox.projects._health import HealthError, fetch_health

pytestmark = pytest.mark.slow_sandbox


CREDENTIALS = {
    "GH_TOKEN": "ghp_sentinel_token_value", "GITHUB_TOKEN": "ghs_sentinel_token_value", "AGE_PRIVATE_KEY": "AGE-SECRET-KEY-1SENTINEL",
    "FACTORY_HOST_SSH_KEY": "/keys/sentinel", "RESOURCE_PLANE_SSH_KEY": "/legacy/keys/sentinel",
    "RESOURCE_PLANE_ADMIN_TOKEN": "sentinel-admin", "SSH_AUTH_SOCK": "/tmp/sentinel.sock",
    "SSH_PRIVATE_KEY": "sentinel-ssh-key", "HTTPS_PROXY": "http://user:sentinel-pass@proxy:3128", "NPM_TOKEN": "sentinel-npm",
}
EXAMPLE = (
    "# Public URL\nNEXT_PUBLIC_APP_URL=http://localhost:3000\n"
    "DATABASE_URL=postgres://postgres:postgres@localhost:5432/app\n"
    "BETTER_AUTH_SECRET=replace-with-32-char-random-secret\nS3_SECRET_ACCESS_KEY=example-secret\nSIGNUP_ALLOWLIST=\n"
)


def project(root: Path, *, database: bool = True, dockerfile: bool = True, compose: bool = True, example: str | None = EXAMPLE) -> Path:
    files = {"package.json": "{}"}
    if dockerfile:
        files["Dockerfile"] = "FROM scratch\n"
    if compose:
        files["docker-compose.yml"] = "services: {}\n"
    if database:
        files["docker-compose.db.yml"] = "services: {}\n"
    if example is not None:
        files[".env.example"] = example
    write_tree(root, files)
    return root


def run(root: Path, docker: FakeDocker, health: FakeLocalHealth | None = None, *, installed=("web", "database"), say=None, **kw):
    return run_clean_room(root, installed, tools(docker, health, **kw), say=say or (lambda _: None))


def test_a_passing_run_builds_migrates_starts_reads_health_and_removes_everything(tmp_path):
    docker, health = FakeDocker(), FakeLocalHealth()
    step = run(project(tmp_path), docker, health)
    assert (step.name, step.status) == ("clean-room", "passed")
    assert docker.keys == ["build", "up database", "run migrate", "up web", "down"]
    assert health.urls[0].startswith("http://127.0.0.1:410") and health.urls[0].endswith("/api/health")
    assert health.required == [{"database": "database"}]
    assert "database migrated" in step.detail and "checks.database" in step.detail and step.detail.endswith("everything removed")


def test_every_command_uses_one_unique_compose_project_and_the_projects_own_compose_files(tmp_path):
    docker = FakeDocker()
    run(project(tmp_path), docker)
    for argv, cwd, _, _ in docker.calls:
        assert cwd == tmp_path
        assert argv[argv.index("-p") + 1] == NAME
        assert argv[argv.index("-f") + 1:argv.index("-f") + 4] == ("docker-compose.yml", "-f", "docker-compose.db.yml")
    assert docker.argv("down")[-4:] == ("-v", "--remove-orphans", "--rmi", "local")
    assert "--profile" in docker.argv("down") and "--profile" in docker.argv("run migrate") and "--profile" not in docker.argv("up web")


def test_a_random_free_web_port_and_a_unique_database_container_and_port_are_set_for_compose(tmp_path):
    docker = FakeDocker()
    run(project(tmp_path), docker)
    env = docker.calls[0][2]
    assert 41000 <= int(env["WEB_PORT"]) < 42000 and 41000 <= int(env["DATABASE_LOCAL_PORT"]) < 42000
    assert env["WEB_PORT"] != env["DATABASE_LOCAL_PORT"] and env["DATABASE_CONTAINER_NAME"] == f"{NAME}-database"


def test_a_project_without_the_database_feature_runs_without_a_database_and_without_migrating(tmp_path):
    docker, health = FakeDocker(), FakeLocalHealth({"status": "ok", "checks": {}})
    step = run(project(tmp_path, database=False), docker, health, installed=("web",))
    assert step.status == "passed" and docker.keys == ["build", "up web", "down"]
    assert all("docker-compose.db.yml" not in call[0] for call in docker.calls)
    assert health.required == [{}] and "no database feature" in step.detail
    assert not any(line.startswith("DATABASE_URL=postgres://postgres:postgres@database") for line in docker.env_files[0].splitlines())


def test_object_storage_is_not_required_because_the_run_starts_no_storage(tmp_path):
    health = FakeLocalHealth({"status": "degraded", "checks": {"database": "ok", "storage": "unavailable"}})
    step = run(project(tmp_path), FakeDocker(), health, installed=("web", "database", "object-storage"))
    assert step.status == "passed" and health.required == [{"database": "database"}]
    assert "no throwaway object storage" in step.detail


@pytest.mark.parametrize("failing, stage, ran", [
    ("build", "build", ["build"]),
    ("up database", "migrate", ["build", "up database"]),
    ("run migrate", "migrate", ["build", "up database", "run migrate"]),
    ("up web", "start", ["build", "up database", "run migrate", "up web", "logs"]),
])
def test_each_failing_stage_is_named_stops_the_run_and_still_removes_everything(tmp_path, failing, stage, ran):
    docker = FakeDocker({failing: CommandResult(1, f"boom in {failing}"), "logs": CommandResult(0, "web exited 3")})
    with pytest.raises(CleanRoomError) as caught:
        run(project(tmp_path), docker)
    assert caught.value.stage == stage and f"boom in {failing}" in caught.value.message
    assert docker.keys == [*ran, "down"]
    if stage == "start":
        assert "web exited 3" in caught.value.message


def test_a_health_check_that_never_turns_ok_is_the_health_stage_with_the_checks_and_the_container_output(tmp_path):
    health = FakeLocalHealth({"status": "degraded", "checks": {"database": "unavailable"}})
    docker = FakeDocker({"logs": CommandResult(0, "ECONNREFUSED database:5432")})
    with pytest.raises(CleanRoomError) as caught:
        run(project(tmp_path), docker, health)
    error = caught.value
    assert error.stage == "health" and "database=unavailable" in error.message and "ECONNREFUSED" in error.message
    assert "migrations have not been applied" in error.message and docker.keys[-2:] == ["logs", "down"]
    assert len(health.urls) == 3  # bounded retries, then the stage fails


def test_a_just_started_app_gets_retries_before_the_health_stage_fails(tmp_path):
    health = FakeLocalHealth(HealthError("/api/health could not be reached (ConnectionRefusedError)"), {"status": "degraded", "checks": {"database": "unavailable"}},
                             {"status": "ok", "checks": {"database": "ok"}})
    assert run(project(tmp_path), FakeDocker(), health).status == "passed" and len(health.urls) == 3


def test_a_timeout_is_reported_as_one_and_each_stage_is_bounded(tmp_path):
    docker = FakeDocker({"build": CommandResult(124, "timed out after 1800 seconds")})
    with pytest.raises(CleanRoomError, match=f"timed out after {BUILD_TIMEOUT} seconds"):
        run(project(tmp_path), docker)
    assert docker.calls[0][3] == BUILD_TIMEOUT
    ok = FakeDocker()
    run(project(tmp_path / "ok"), ok)
    assert all(0 < call[3] <= BUILD_TIMEOUT for call in ok.calls)


def test_the_cleanup_runs_when_a_stage_raises_and_the_error_is_not_swallowed(tmp_path):
    def explode() -> None:
        raise RuntimeError("docker socket vanished")

    docker = FakeDocker(before={"run migrate": explode})
    with pytest.raises(RuntimeError, match="vanished"):
        run(project(tmp_path), docker)
    assert docker.keys == ["build", "up database", "run migrate", "down"]


def test_the_cleanup_runs_on_ctrl_c(tmp_path):
    def interrupt() -> None:
        raise KeyboardInterrupt

    docker = FakeDocker(before={"up web": interrupt})
    with pytest.raises(KeyboardInterrupt):
        run(project(tmp_path), docker)
    assert docker.keys[-1] == "down"


def test_the_cleanup_runs_on_sigterm_and_the_signal_handlers_are_restored(tmp_path):
    before = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGHUP)}

    def terminate() -> None:
        os.kill(os.getpid(), signal.SIGTERM)

    docker = FakeDocker(before={"run migrate": terminate})
    with pytest.raises(SystemExit) as caught:
        run(project(tmp_path), docker)
    assert caught.value.code == 128 + signal.SIGTERM and docker.keys == ["build", "up database", "run migrate", "down"]
    assert {number: signal.getsignal(number) for number in before} == before


def test_a_cleanup_that_fails_is_reported_with_the_command_that_finishes_it_and_does_not_change_the_result(tmp_path):
    said: list[str] = []
    docker = FakeDocker({"down": CommandResult(1, "daemon busy")})
    step = run(project(tmp_path), docker, say=said.append)
    assert step.status == "passed"
    assert said and "cleanup failed" in said[0] and f"docker compose -p {NAME} down -v --remove-orphans" in said[0]


def test_a_cleanup_that_raises_does_not_hide_the_stage_failure(tmp_path):
    def boom() -> None:
        raise OSError("gone")

    said: list[str] = []
    docker = FakeDocker({"build": CommandResult(1, "build broke")}, before={"down": boom})
    with pytest.raises(CleanRoomError, match="build broke"):
        run(project(tmp_path), docker, say=said.append)
    assert any("cleanup failed" in line for line in said)


@pytest.mark.parametrize("kwargs, missing", [({"dockerfile": False}, "Dockerfile"), ({"compose": False}, "docker-compose.yml")])
def test_a_project_without_the_web_docker_files_is_skipped_with_the_reason_and_nothing_runs(tmp_path, kwargs, missing):
    docker = FakeDocker()
    step = run(project(tmp_path, **kwargs), docker)
    assert (step.name, step.status) == ("clean-room", "skipped")
    assert missing in step.detail and "nothing to run" in step.detail
    assert docker.calls == [] and not (tmp_path / ".env").exists()


def test_no_factory_credential_reaches_a_docker_command_whatever_the_operators_environment_holds(tmp_path, monkeypatch):
    for key, value in CREDENTIALS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("HOME", "/home/operator")
    docker = FakeDocker()
    clean = tools(docker)
    clean.environ = None  # the real default: the process environment, filtered
    run_clean_room(project(tmp_path), ("web", "database"), clean, say=lambda _: None)
    assert docker.calls
    for argv, _, env, _ in docker.calls:
        assert not set(CREDENTIALS) & env.keys()
        assert set(env) <= DOCKER_ENV_KEYS | {"WEB_PORT", "DATABASE_LOCAL_PORT", "DATABASE_CONTAINER_NAME", "BUILDKIT_PROGRESS", "NO_COLOR"}
        assert not any(value in " ".join((*argv, *env.values())) for value in CREDENTIALS.values())
        assert env["HOME"] == "/home/operator"


def test_docker_settings_pass_through_and_nothing_else_does(tmp_path):
    source = {"PATH": "/usr/bin", "HOME": "/h", "DOCKER_HOST": "ssh://builder", "DOCKER_CONFIG": "/h/.docker", "GH_TOKEN": "x" * 20,
              "NODE_OPTIONS": "--require /evil.js", "HTTP_PROXY": "http://u:p@proxy", "PNPM_HOME": "/pnpm"}
    docker = FakeDocker()
    run(project(tmp_path), docker, environ=source)
    env = docker.calls[0][2]
    assert env["DOCKER_HOST"] == "ssh://builder" and env["DOCKER_CONFIG"] == "/h/.docker" and env["PATH"] == "/usr/bin"
    assert not {"GH_TOKEN", "NODE_OPTIONS", "HTTP_PROXY", "PNPM_HOME"} & env.keys()


def test_the_throwaway_env_holds_the_examples_values_with_random_secrets_and_the_throwaway_database(tmp_path, monkeypatch):
    for key, value in CREDENTIALS.items():
        monkeypatch.setenv(key, value)
    # An operator's .env is never read: not the project's own working copy, not the one in the factory root or the cwd.
    root = project(tmp_path / "project")
    (root / ".env").write_text("OPERATOR_VALUE=operator-sentinel\nBETTER_AUTH_SECRET=operator-real-secret\n")
    (tmp_path / ".env").write_text("FACTORY_VALUE=factory-sentinel\n")
    monkeypatch.chdir(tmp_path)
    docker = FakeDocker()
    run(root, docker)
    text = docker.env_files[0]
    lines = dict(line.split("=", 1) for line in text.splitlines() if "=" in line and not line.startswith("#"))
    assert "# Public URL" in text and lines["NEXT_PUBLIC_APP_URL"] == "http://localhost:3000" and lines["SIGNUP_ALLOWLIST"] == ""
    assert lines["DATABASE_URL"] == "postgres://postgres:postgres@database:5432/app"
    for name in ("BETTER_AUTH_SECRET", "S3_SECRET_ACCESS_KEY"):
        assert len(lines[name]) >= 32 and lines[name] not in {"replace-with-32-char-random-secret", "example-secret", "operator-real-secret"}
    assert not any(value in text for value in (*CREDENTIALS.values(), "operator-sentinel", "operator-real-secret", "factory-sentinel"))
    again = FakeDocker()
    run(project(tmp_path / "second"), again)
    assert dict(line.split("=", 1) for line in again.env_files[0].splitlines() if "=" in line)["BETTER_AUTH_SECRET"] != lines["BETTER_AUTH_SECRET"]


def test_the_env_file_is_private_and_exists_even_without_an_example(tmp_path):
    docker = FakeDocker()
    root = project(tmp_path, example=None)
    run(root, docker)
    assert docker.env_files[0] == "DATABASE_URL=postgres://postgres:postgres@database:5432/app\n"
    assert (root / ".env").stat().st_mode & 0o777 == 0o600
    bare = FakeDocker()
    run(project(tmp_path / "bare", database=False, example=None), bare, installed=("web",))
    assert bare.env_files[0] == "\n"


def test_output_never_shows_the_throwaway_secrets_or_the_operators_token(tmp_path):
    token = "ghp_" + "t" * 30

    def leaks(env_text: str) -> CommandResult:
        secret = next(line.split("=", 1)[1] for line in env_text.splitlines() if line.startswith("BETTER_AUTH_SECRET="))
        return CommandResult(1, f"Error: auth secret {secret} rejected; clone https://x-access-token:{token}@github.com/o/r")

    docker = FakeDocker({"build": leaks})
    with pytest.raises(CleanRoomError) as caught:
        run_clean_room(project(tmp_path), ("web", "database"), tools(docker), say=lambda _: None, secrets_to_hide=(token,))
    message = caught.value.message
    secret = next(line.split("=", 1)[1] for line in docker.env_files[0].splitlines() if line.startswith("BETTER_AUTH_SECRET="))
    assert len(secret) >= 32 and secret not in message and token not in message
    assert "***" in message and "rejected" in message


@pytest.mark.parametrize("failing", ["compose version", "info"])
def test_docker_that_is_not_there_stops_with_a_clear_message(tmp_path, failing):
    docker = FakeDocker({failing: CommandResult(127, "docker: command not found")})
    with pytest.raises(CleanRoomError) as caught:
        require_docker(tools(docker, scratch=tmp_path))
    assert caught.value.stage == "docker"
    assert "Docker is required where verify runs" in caught.value.message and "no flag to skip it" in caught.value.message
    assert not CREDENTIALS.keys() & docker.calls[0][2].keys()


def test_docker_that_answers_passes_the_check(tmp_path):
    docker = FakeDocker()
    require_docker(tools(docker, scratch=tmp_path))
    assert docker.keys == ["compose version", "info"]


def test_the_health_read_accepts_http_only_for_the_runs_own_loopback_port():
    import http.server
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status": "ok", "checks": {"database": "ok"}}')

        def log_message(self, *_):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert fetch_health(f"http://127.0.0.1:{server.server_port}/api/health")["status"] == "ok"
    finally:
        server.shutdown()
        server.server_close()
    for url in ("http://localhost:3000/api/health", "http://127.0.0.1/api/health", "http://127.0.0.1:80@evil.example/api/health",
                "http://10.0.0.5:3000/api/health", "http://my-app.example.test/api/health"):
        with pytest.raises(HealthError, match="https"):
            fetch_health(url)
