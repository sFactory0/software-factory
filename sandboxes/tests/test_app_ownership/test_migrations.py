"""deploy-app runs the compose `migrate` service when the project defines it, and reports every skip."""

import pytest

from sandbox.app_deploy import deploy_app

pytestmark = pytest.mark.slow_sandbox


COMPOSE_WITH_MIGRATE = (
    "services:\n"
    "  web:\n"
    "    image: test\n"
    "  migrate:\n"
    "    image: test\n"
    "    profiles: [migrate]\n"
)


def test_project_without_own_migrations_still_runs_the_migrate_service(apps, capsys):
    local = apps.project("my-app")
    (local / "docker-compose.yml").write_text(COMPOSE_WITH_MIGRATE)
    assert not (local / "apps/web/drizzle").exists()

    result = deploy_app(apps.request(local), repo_root=apps.factory)

    assert result.migrated
    assert apps.ingress.state()["migrations"] == 1
    assert "Applying Drizzle database migrations" in capsys.readouterr().out


def test_skip_is_reported_when_there_is_nothing_to_migrate(apps, capsys):
    local = apps.project("my-app")

    result = deploy_app(apps.request(local), repo_root=apps.factory)

    assert not result.migrated
    assert apps.ingress.state().get("migrations", 0) == 0
    assert "skipping database migrations" in capsys.readouterr().out


def test_skip_migrate_flag_skips_even_with_a_migrate_service_and_says_so(apps, capsys):
    local = apps.project("my-app")
    (local / "docker-compose.yml").write_text(COMPOSE_WITH_MIGRATE)

    result = deploy_app(apps.request(local, skip_migrate=True), repo_root=apps.factory)

    assert not result.migrated
    assert apps.ingress.state().get("migrations", 0) == 0
    assert "--skip-migrate" in capsys.readouterr().out
