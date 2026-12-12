"""The `auth` and `styling` feature packages (ADR 0135, 0137, 0139) and the reworked web base.

The behavior tests are TypeScript and run against PostgreSQL 16 in
`app-template/packages/auth/tests` and `app-template/integration/tests`; these checks pin
the shape that Python tooling (registry, release workflow, `create-app`) depends on.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "app-template"
FEATURES = json.loads((TEMPLATE / "features.json").read_text(encoding="utf-8"))["features"]
WORKFLOW = REPO / ".github" / "workflows" / "app-template-packages.yml"


def _package(name: str) -> dict:
    return json.loads((TEMPLATE / "packages" / name / "package.json").read_text(encoding="utf-8"))


# --- registry ------------------------------------------------------------------------------


def test_registry_entries_match_the_packages_and_keep_the_scope():
    assert FEATURES["auth"]["package"] == "@software-factory/auth" == _package("auth")["name"]
    assert FEATURES["styling"]["package"] == "@software-factory/styling" == _package("styling")["name"]
    assert FEATURES["auth"]["source"] == "packages/auth"
    assert FEATURES["styling"]["source"] == "packages/styling"
    assert FEATURES["auth"]["version"] == _package("auth")["version"] == "1.1.0"
    assert FEATURES["styling"]["version"] == _package("styling")["version"] == "1.0.0"


def test_auth_requires_web_and_database_and_styling_requires_web():
    assert set(FEATURES["auth"]["requires"]) == {"web", "database"}
    assert FEATURES["styling"]["requires"] == ["web"]


# --- styling -------------------------------------------------------------------------------


def test_styling_exports_the_theme_css_and_the_ts_tokens_prebuilt():
    exports = _package("styling")["exports"]
    assert exports["./theme.css"] == "./dist/theme.css"
    for subpath in ("preset", "colors", "typography", "spacing", "radii"):
        assert exports[f"./{subpath}"]["default"] == f"./dist/{subpath}.js"
    assert (TEMPLATE / "packages" / "styling" / "src" / "theme.css").is_file()
    # A CSS import must not be tree-shaken away by a bundler.
    assert _package("styling")["sideEffects"] == ["**/*.css"]


# --- auth ----------------------------------------------------------------------------------


def test_auth_package_dependencies():
    manifest = _package("auth")
    assert "better-auth" in manifest["dependencies"]
    assert "drizzle-orm" in manifest["peerDependencies"]
    assert "migrations" in manifest["files"]


def test_auth_tables_and_migrations_live_only_in_the_factory_schema():
    folders = sorted((TEMPLATE / "packages" / "auth" / "migrations").iterdir())
    assert folders, "the package ships a migration folder"
    sql = "\n".join((folder / "migration.sql").read_text(encoding="utf-8") for folder in folders)
    # The database feature creates the schema first, so creating it again must not fail.
    assert 'CREATE SCHEMA IF NOT EXISTS "factory"' in sql
    assert not re.search(r'CREATE SCHEMA "factory"', sql)
    tables = re.findall(r'CREATE TABLE "([^"]+)"\."([^"]+)"', sql)
    assert {name for _, name in tables} == {"user", "session", "account", "verification"}
    assert {schema for schema, _ in tables} == {"factory"}
    assert not re.search(r'CREATE TABLE "[^".]+"\s*\(', sql), "no table outside the factory schema"


def test_auth_migrations_are_tracked_in_their_own_table_outside_the_factory_schema():
    config = (TEMPLATE / "packages" / "auth" / "drizzle.config.ts").read_text(encoding="utf-8")
    assert 'schema: "drizzle"' in config and '"__factory_auth_migrations"' in config
    migrate = (TEMPLATE / "packages" / "auth" / "src" / "migrate.ts").read_text(encoding="utf-8")
    assert 'name: "auth"' in migrate


# --- web base ------------------------------------------------------------------------------


def test_web_base_does_not_depend_on_a_theme_or_styling_package():
    base = TEMPLATE / "apps" / "web" / "base"
    manifest = json.loads((base / "package.json").read_text(encoding="utf-8"))
    names = {*manifest.get("dependencies", {}), *manifest.get("devDependencies", {})}
    assert not {name for name in names if "theme" in name or "styling" in name}
    config = (base / "next.config.ts").read_text(encoding="utf-8")
    assert "theme" not in config and "styling" not in config
    # The tokens are inline, so the stylesheet needs no package to compile.
    css = (base / "app" / "globals.css").read_text(encoding="utf-8")
    assert '@import "tailwindcss"' in css and "@theme {" in css
    assert "@repo/" not in css


def test_the_template_no_longer_copies_theme_or_types_packages_into_projects():
    """`create-app` depends on the released packages instead (ADR 0137, ADR 0141)."""
    assert sorted(path.name for path in (TEMPLATE / "packages").iterdir()) == ["auth", "db", "storage", "styling", "web"]
    scaffolder = (REPO / "sandboxes/sandbox/app_scaffolder/_template.py").read_text(encoding="utf-8")
    assert '"packages" / "theme"' not in scaffolder and '"packages" / "types"' not in scaffolder
    assert not (TEMPLATE / "apps" / "web" / "overlay-db").exists() and not (TEMPLATE / "apps" / "web" / "overlay-auth").exists()


# --- CI ------------------------------------------------------------------------------------


def test_ci_runs_the_auth_and_styling_tests_and_is_manual_only():
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    steps = workflow["jobs"]["packages"]["steps"]
    ran = "\n".join(step.get("run", "") for step in steps)
    for name in ("auth", "styling"):
        assert name in ran
    auth_step = next(step for step in steps if "auth" in step.get("run", "") and "styling" in step.get("run", ""))
    assert auth_step["env"]["REQUIRE_DOCKER_INTEGRATION"] == "1", "the auth tests must not skip in CI"
    triggers = workflow.get(True) or workflow.get("on")
    assert set(triggers) == {"workflow_dispatch"}, "workflows are manual-dispatch only (ADR 0179)"
    assert "npm publish" not in text, "nothing is published from the test workflow"
