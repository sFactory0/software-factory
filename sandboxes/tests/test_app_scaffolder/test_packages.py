"""create-app writes project-owned local workspace modules, glue and payload files."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from sandbox.app_scaffolder import AppScaffoldRequest, scaffold_app

pytestmark = pytest.mark.slow_sandbox


REAL_RUN = subprocess.run
ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = ROOT / "app-template"


@pytest.fixture
def scaffold(tmp_path: Path, app_template: Path):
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


def test_workspace_dependencies_are_local_and_no_tarball_url_is_written(scaffold):
    result = scaffold(mobile_app=True)
    dependencies = web_manifest(result.project_dir)["dependencies"]
    for alias in ("@repo/web", "@repo/styling", "@repo/db", "@repo/auth"):
        assert dependencies[alias] == "workspace:*"
    assert "@repo/storage" not in dependencies
    mobile = json.loads((result.project_dir / "apps" / "mobile" / "package.json").read_text(encoding="utf-8"))
    assert mobile["dependencies"]["@repo/styling"] == "workspace:*"
    assert mobile["dependencies"]["@repo/web"] == "workspace:*"
    project = result.project_dir
    assert not (project / ".npmrc").exists()
    assert not list(project.rglob("*.tgz"))
    for forbidden in ("features.json", "VERSION", "scripts/assert-prebuilt.mjs"):
        assert not (project / forbidden).exists(), forbidden
    text = "\n".join(path.read_text(encoding="utf-8", errors="ignore") for path in project.rglob("package.json"))
    assert "NODE_AUTH_TOKEN" not in text
    assert "github.com/sFactory0/software-factory/releases" not in text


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


def test_payload_files_are_copied_as_project_owned_files(scaffold):
    project = scaffold(db=True, auth=True).project_dir
    for path in (
        "Dockerfile",
        ".dockerignore",
        "docker-compose.yml",
        "pnpm-workspace.yaml",
        ".github/workflows/factory-image.yml",
        "docker-compose.db.yml",
        "apps/web/drizzle.config.ts",
    ):
        assert (project / path).is_file(), path
        assert (project / path).read_bytes() == (TEMPLATE / "packages" / ("db" if "db" in path or "drizzle" in path else "web") / "payload" / path).read_bytes(), path
    assert not (project / "docker-compose.storage.yml").exists()
    for path in (
        "packages/web/src/index.ts",
        "packages/styling/src/theme.css",
        "packages/db/src/index.ts",
        "packages/auth/src/index.ts",
    ):
        assert (project / path).is_file(), path
    for path in project.rglob("*"):
        if path.is_file() and path.suffix in {".ts", ".tsx", ".yml", ".yaml", ".md", ".json"}:
            text = path.read_text(encoding="utf-8", errors="ignore")
            assert "Factory-Owned" not in text and "Factory-owned" not in text, path


def test_auth_requires_the_database_starter(scaffold, tmp_path):
    with pytest.raises(ValueError, match="--auth requires --db"):
        scaffold(db=False, auth=True)
    assert not (tmp_path / "my-app").exists(), "nothing is written for an invalid selection"


def test_install_runs_ordinary_pnpm_install(scaffold, tmp_path, monkeypatch):
    commands = []

    def run(command, **kwargs):
        if command[0] != "pnpm":
            return REAL_RUN(command, **kwargs)
        commands.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr("sandbox.app_scaffolder._install.shutil.which", lambda name: "/usr/bin/pnpm")
    monkeypatch.setattr("sandbox.app_scaffolder._install.subprocess.run", run)
    result = scaffold(db=True, auth=True, install=True)
    assert commands == [["pnpm", "install", "--prefer-offline"]]
    assert result.installed_deps and result.install_message is None


def test_failed_install_is_reported_as_an_install_failure(scaffold, monkeypatch):
    monkeypatch.setattr("sandbox.app_scaffolder._install.shutil.which", lambda name: "/usr/bin/pnpm")
    monkeypatch.setattr(
        "sandbox.app_scaffolder._install.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 1),
    )
    result = scaffold(db=True, auth=True, install=True)
    assert not result.installed_deps
    assert "`pnpm install` failed" in result.install_message
    for path in ("Dockerfile", "docker-compose.yml", "docker-compose.db.yml", "apps/web/drizzle.config.ts", "pnpm-workspace.yaml"):
        assert (result.project_dir / path).is_file(), path


def test_without_install_the_project_is_complete_and_no_message_is_printed(scaffold):
    result = scaffold(db=True, install=False)
    assert result.install_message is None and not result.installed_deps
    assert (result.project_dir / "Dockerfile").is_file()
