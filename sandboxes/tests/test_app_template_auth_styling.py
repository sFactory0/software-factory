"""The starter source modules for web, db, auth and styling, and the project-owned web base."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "app-template"


def _package(name: str) -> dict:
    return json.loads((TEMPLATE / "packages" / name / "package.json").read_text(encoding="utf-8"))


def test_starter_packages_are_local_workspace_modules_without_release_machinery():
    for name in ("web", "db", "auth", "styling", "storage"):
        manifest = _package(name)
        assert manifest["name"] == f"@repo/{name}"
        assert manifest.get("private") is True
        assert "files" not in manifest
        assert "prepack" not in manifest.get("scripts", {})
    assert not (TEMPLATE / "features.json").exists()
    assert not (TEMPLATE / "VERSION").exists()
    assert not (TEMPLATE / "scripts" / "assert-prebuilt.mjs").exists()
    assert not (REPO / ".github" / "workflows" / "app-template-release.yml").exists()
    assert not (REPO / ".github" / "workflows" / "app-template-packages.yml").exists()


def test_styling_exports_the_theme_css_and_the_ts_tokens():
    exports = _package("styling")["exports"]
    assert exports["./theme.css"] == "./dist/theme.css"
    for subpath in ("preset", "colors", "typography", "spacing", "radii"):
        assert exports[f"./{subpath}"]["default"] == f"./dist/{subpath}.js"
    assert (TEMPLATE / "packages" / "styling" / "src" / "theme.css").is_file()
    assert _package("styling")["sideEffects"] == ["**/*.css"]


def test_auth_starter_dependencies_and_migrations():
    manifest = _package("auth")
    assert "better-auth" in manifest["dependencies"]
    assert "drizzle-orm" in manifest["peerDependencies"]
    folders = sorted((TEMPLATE / "packages" / "auth" / "migrations").iterdir())
    assert folders, "the auth starter ships a migration folder"
    sql = "\n".join((folder / "migration.sql").read_text(encoding="utf-8") for folder in folders)
    assert 'CREATE SCHEMA IF NOT EXISTS "factory"' in sql
    assert not re.search(r'CREATE SCHEMA "factory"', sql)
    tables = re.findall(r'CREATE TABLE "([^"]+)"\."([^"]+)"', sql)
    assert {name for _, name in tables} == {"user", "session", "account", "verification"}
    assert {schema for schema, _ in tables} == {"factory"}
    assert not re.search(r'CREATE TABLE "[^".]+"\s*\(', sql), "no table outside the factory schema"
    migrate = (TEMPLATE / "packages" / "auth" / "src" / "migrate.ts").read_text(encoding="utf-8")
    assert 'name: "auth"' in migrate


def test_web_base_has_inline_tokens_and_create_app_replaces_them_with_the_local_styling_module():
    base = TEMPLATE / "apps" / "web" / "base"
    manifest = json.loads((base / "package.json").read_text(encoding="utf-8"))
    names = {*manifest.get("dependencies", {}), *manifest.get("devDependencies", {})}
    assert not {name for name in names if "theme" in name or "styling" in name}
    css = (base / "app" / "globals.css").read_text(encoding="utf-8")
    assert '@import "tailwindcss"' in css and "@theme {" in css
    assert "@repo/" not in css
    theme = (TEMPLATE / "packages" / "styling" / "src" / "theme.css").read_text(encoding="utf-8")
    for token in ("--color-primary: #cc785c;", "--radius-pill: 9999px;"):
        assert token in css and token in theme


def test_template_layout_has_no_release_workflows_or_manifest():
    files = [path.relative_to(REPO).as_posix() for path in TEMPLATE.rglob("*") if path.is_file()]
    for removed in ("features.json", "VERSION", "scripts/assert-prebuilt.mjs"):
        assert not any(path == f"app-template/{removed}" for path in files), removed
    for path in files:
        if path.endswith(".yml") or path.endswith(".yaml"):
            continue
        if "node_modules" in path or path.startswith("app-template/integration/"):
            continue
        text = (REPO / path).read_text(encoding="utf-8", errors="ignore")
        assert "Factory-owned" not in text and "Factory-Owned" not in text, path
