"""create-app adopts Factory Features as released packages (ADR 0135, 0137, 0141): URL dependencies, glue, payload, install."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from projects_support import install_scaffold_packages

from sandbox.app_scaffolder import AppScaffoldRequest, scaffold_app
from sandbox.app_scaffolder._features import select_features
from sandbox.projects._registry import load_registry

pytestmark = pytest.mark.slow_sandbox


REAL_RUN = subprocess.run
ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = ROOT / "app-template"
REGISTRY = load_registry(TEMPLATE)


@pytest.fixture
def scaffold(tmp_path: Path, app_template: Path):
    """Scaffolds project `name` under tmp_path from the session's read-only App Template copy."""

    def create(name: str = "my-app", **options):
        options = {"install": False, "git": False, "skills": False, **options}
        return scaffold_app(
            AppScaffoldRequest(
                project_name=name,
                project_dir=tmp_path / name,
                template_dir=app_template,
                **options,
            )
        )

    return create


def web_manifest(project: Path) -> dict:
    return json.loads((project / "apps" / "web" / "package.json").read_text(encoding="utf-8"))


def test_dependencies_are_the_release_urls_the_registry_computes(scaffold):
    result = scaffold(mobile_app=True)
    dependencies = web_manifest(result.project_dir)["dependencies"]
    for feature_id, alias in (
        ("web", "@repo/web"),
        ("styling", "@repo/styling"),
        ("database", "@repo/db"),
        ("auth", "@repo/auth"),
    ):
        assert dependencies[alias] == REGISTRY.tarball_url(feature_id, REGISTRY.features[feature_id].version)
        assert dependencies[alias].startswith(
            "https://github.com/sFactory0/software-factory/releases/download/app-template/"
        )
    assert "@repo/storage" not in dependencies, "create-app has no option that adopts object storage"
    # Nothing hard-coded: a version bump in the registry moves the URL.
    assert REGISTRY.features["database"].version in dependencies["@repo/db"]
    mobile = json.loads((result.project_dir / "apps" / "mobile" / "package.json").read_text(encoding="utf-8"))
    assert mobile["dependencies"]["@repo/styling"] == REGISTRY.tarball_url("styling", "1.0.0")
    assert mobile["dependencies"]["@repo/web"] == REGISTRY.tarball_url("web", REGISTRY.features["web"].version)


def test_no_registry_file_token_or_vendored_package_is_written(scaffold):
    project = scaffold(mobile_app=True).project_dir
    assert not (project / ".npmrc").exists()
    assert not (project / "packages").exists(), "theme and types are packages now, not copied directories"
    assert not list(project.rglob("*.tgz"))
    text = "\n".join(path.read_text(encoding="utf-8", errors="ignore") for path in project.rglob("package.json"))
    assert "NODE_AUTH_TOKEN" not in text and "workspace:" not in text


def test_the_web_app_does_not_share_the_name_of_the_web_package_alias(scaffold):
    manifest = web_manifest(scaffold("My Cool App!").project_dir)
    assert manifest["name"] == "my-cool-app-web"
    assert "@repo/web" in manifest["dependencies"]


def test_glue_files_are_written_once_from_the_templates(scaffold):
    web = scaffold(db=True, auth=True).project_dir / "apps" / "web"
    assert 'import { createDb } from "@repo/db"' in (web / "db" / "index.ts").read_text(encoding="utf-8")
    assert "createAuth({ db, schema: authSchema })" in (web / "lib" / "auth.ts").read_text(encoding="utf-8")
    assert "toNextJsHandler" in (web / "app" / "api" / "auth" / "[...all]" / "route.ts").read_text(encoding="utf-8")
    health = (web / "app" / "api" / "health" / "route.ts").read_text(encoding="utf-8")
    assert "databaseCheck(db)" in health and "createHealthHandler" in health
    migrate = (web / "scripts" / "migrate.mjs").read_text(encoding="utf-8")
    assert "factoryMigrations: [dbMigrations, authMigrations]" in migrate


def test_database_without_auth_migrates_only_the_database_tables(scaffold):
    web = scaffold(db=True, auth=False).project_dir / "apps" / "web"
    migrate = (web / "scripts" / "migrate.mjs").read_text(encoding="utf-8")
    assert "factoryMigrations: [dbMigrations]," in migrate and "authMigrations" not in migrate
    assert not (web / "lib" / "auth.ts").exists()
    assert "@repo/auth" not in web_manifest(web.parent.parent)["dependencies"]


def test_web_only_health_route_has_no_checks(scaffold):
    web = scaffold(db=False, auth=False).project_dir / "apps" / "web"
    assert "createHealthHandler()" in (web / "app" / "api" / "health" / "route.ts").read_text(encoding="utf-8")
    assert not (web / "db").exists() and not (web / "scripts").exists()


def test_the_starter_imports_the_styling_package_instead_of_an_inline_theme(scaffold):
    css = (scaffold().project_dir / "apps" / "web" / "app" / "globals.css").read_text(encoding="utf-8")
    assert '@import "@repo/styling/theme.css";' in css and "@theme" not in css


def test_payload_files_are_the_packages_files_and_nothing_else_is_copied(scaffold):
    project = scaffold(db=True, auth=True).project_dir
    expected = {
        path: TEMPLATE / feature.source / "payload" / path
        for feature in REGISTRY.features.values()
        for path in feature.payload
        if feature.feature_id in {"web", "database"}
    }
    assert expected
    for path, source in expected.items():
        assert (project / path).read_bytes() == source.read_bytes(), path
    assert not (project / "docker-compose.storage.yml").exists()


def test_auth_requires_the_database_feature(scaffold, tmp_path):
    with pytest.raises(ValueError, match="--auth requires --db"):
        scaffold(db=False, auth=True)
    assert not (tmp_path / "my-app").exists(), "nothing is written for an invalid selection"


def test_selection_follows_the_options():
    ids = lambda **kw: [
        f.feature_id
        for f in select_features(
            REGISTRY,
            **{"db": False, "auth": False, "mobile_app": False, "skills": False, **kw},
        )
    ]  # noqa: E731
    assert ids() == ["web", "styling"]
    assert ids(db=True) == ["web", "styling", "database"]
    assert ids(db=True, auth=True, mobile_app=True, skills=True) == [
        "web",
        "styling",
        "auth",
        "database",
        "mobile",
        "agent-skills",
    ]
    assert {
        f.feature_id: f.version for f in select_features(REGISTRY, db=True, auth=False, mobile_app=False, skills=False)
    }["database"] == "1.2.0"


def test_install_runs_the_payload_sync_against_the_installed_packages(scaffold, tmp_path, monkeypatch):
    project = tmp_path / "my-app"
    commands = []

    def run(command, **kwargs):
        if command[0] != "pnpm":
            return REAL_RUN(command, **kwargs)
        commands.append(command)
        install_scaffold_packages(
            project,
            REGISTRY,
            TEMPLATE,
            payload_overrides={"Dockerfile": "# released\n"},
        )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr("sandbox.app_scaffolder._install.shutil.which", lambda name: "/usr/bin/pnpm")
    monkeypatch.setattr("sandbox.app_scaffolder._install.subprocess.run", run)
    result = scaffold(db=True, auth=True, install=True)
    assert commands == [["pnpm", "install", "--prefer-offline"]]
    assert result.installed_deps and result.install_message is None
    # The installed package decides: its Dockerfile replaced the local template's copy.
    assert (project / "Dockerfile").read_text(encoding="utf-8") == "# released\n"
    assert result.payload_resynced == ("Dockerfile",)


def _pnpm_fails(command, **kwargs):
    return subprocess.CompletedProcess(command, 1) if command[0] == "pnpm" else REAL_RUN(command, **kwargs)


def test_github_unreachable_leaves_a_complete_local_scaffold_and_says_why(scaffold, monkeypatch):
    monkeypatch.setattr("sandbox.app_scaffolder._install.shutil.which", lambda name: "/usr/bin/pnpm")
    monkeypatch.setattr("sandbox.app_scaffolder._install.subprocess.run", _pnpm_fails)
    monkeypatch.setattr("sandbox.app_scaffolder._install.github_reachable", lambda: False)
    result = scaffold(db=True, auth=True, install=True)
    assert not result.installed_deps
    assert "github.com cannot be reached" in result.install_message
    assert "no registry and no token" in result.install_message
    assert "pnpm install" in result.install_message and "projects sync" in result.install_message
    project = result.project_dir
    for path in (
        "Dockerfile",
        "docker-compose.yml",
        "docker-compose.db.yml",
        "apps/web/drizzle.config.ts",
        "pnpm-workspace.yaml",
    ):
        assert (project / path).is_file(), path
    assert not (project / "pnpm-lock.yaml").exists()


def test_a_failed_install_with_github_reachable_is_reported_as_an_install_failure(scaffold, monkeypatch):
    monkeypatch.setattr("sandbox.app_scaffolder._install.shutil.which", lambda name: "/usr/bin/pnpm")
    monkeypatch.setattr("sandbox.app_scaffolder._install.subprocess.run", _pnpm_fails)
    monkeypatch.setattr("sandbox.app_scaffolder._install.github_reachable", lambda: True)
    message = scaffold(install=True).install_message
    assert "`pnpm install` failed" in message and "cannot be reached" not in message


def test_without_install_the_project_is_complete_and_no_message_is_printed(scaffold):
    result = scaffold(db=True, install=False)
    assert result.install_message is None and not result.installed_deps
    assert (result.project_dir / "Dockerfile").is_file()
