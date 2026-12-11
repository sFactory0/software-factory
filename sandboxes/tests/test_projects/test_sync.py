"""`projects sync`: payload files of the installed factory packages are copied into a project checkout (ADR 0137)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from projects_support import ROOT, write_tree
from sandbox.projects._cli import main as projects_main
from sandbox.projects._registry import load_registry, parse_registry
from sandbox.projects._sync import SyncError, installed_packages, sync_project
from sandbox.projects._sync_cli import resolve_checkout

REGISTRY_JSON = {
    "schemaVersion": 1,
    "features": {
        "web": {"package": "@software-factory/web", "source": "packages/web", "version": "1.0.0", "requires": [],
                "payload": ["Dockerfile", "docker-compose.yml"], "libraries": []},
        "database": {"package": "@software-factory/db", "source": "packages/db", "version": "1.0.0",
                     "requires": ["web"], "payload": ["apps/web/drizzle.config.ts"], "libraries": ["pg"]},
        "agent-skills": {"package": None, "source": None, "version": "1.0.0", "requires": [], "payload": [],
                         "libraries": []},
    },
}
REGISTRY = parse_registry(json.dumps(REGISTRY_JSON))
HEADER = "# Factory-owned (ADR 0137): synced by `modal-sandbox projects sync`, never edited by hand.\n"
PAYLOADS = {
    "web": {"Dockerfile": HEADER + "FROM node:20-alpine\n", "docker-compose.yml": HEADER + "services:\n  web: {}\n"},
    "db": {"apps/web/drizzle.config.ts": "// Factory-owned (ADR 0137)\nexport default {};\n"},
}


def install(project: Path, name: str, payload: dict[str, str], *, package_name: str | None = None,
            version: str = "1.0.0", at: str = "node_modules/@repo") -> Path:
    """A fixture package as `node_modules` holds it after an install: package.json plus payload/."""
    root = project / at / name
    manifest = json.dumps({"name": package_name or f"@software-factory/{name}", "version": version})
    write_tree(root, {"package.json": manifest, **{f"payload/{path}": body for path, body in payload.items()}})
    return root


def project_with(tmp_path: Path, *, web: bool = True, database: bool = True, spec: str = "https://example.invalid/pkg.tgz") -> Path:
    project = tmp_path / "my-app"
    dependencies = {"next": "16.3.4"}
    if web:
        dependencies["@repo/web"] = spec
        install(project, "web", PAYLOADS["web"])
    if database:
        dependencies["@repo/db"] = spec
        install(project, "db", PAYLOADS["db"])
    write_tree(project, {"package.json": json.dumps({"name": "my-app", "dependencies": dependencies})})
    return project


def tree(project: Path) -> dict[str, str]:
    return {p.relative_to(project).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(project.rglob("*")) if p.is_file() and "node_modules" not in p.parts}


def test_the_registry_reader_exposes_each_features_payload_list():
    assert REGISTRY.features["web"].payload == ("Dockerfile", "docker-compose.yml")
    assert REGISTRY.features["agent-skills"].payload == ()
    assert load_registry(ROOT / "app-template").features["database"].payload == (
        "apps/web/drizzle.config.ts", "docker-compose.db.yml")


def test_sync_copies_every_payload_file_and_reports_what_it_added(tmp_path):
    project = project_with(tmp_path)
    report = sync_project(project, REGISTRY)
    assert report.applied
    assert {(c.path, c.status) for c in report.changes} == {
        ("Dockerfile", "added"), ("docker-compose.yml", "added"), ("apps/web/drizzle.config.ts", "added")}
    assert (project / "Dockerfile").read_text() == PAYLOADS["web"]["Dockerfile"]
    assert (project / "apps/web/drizzle.config.ts").read_text() == PAYLOADS["db"]["apps/web/drizzle.config.ts"]


def test_sync_is_idempotent_and_does_not_rewrite_unchanged_files(tmp_path):
    project = project_with(tmp_path)
    sync_project(project, REGISTRY)
    before = {p: p.stat().st_mtime_ns for p in project.rglob("*") if p.is_file() and "node_modules" not in p.parts}
    again = sync_project(project, REGISTRY)
    assert not again.differing and {c.status for c in again.changes} == {"same"}
    assert before == {p: p.stat().st_mtime_ns for p in before}


def test_sync_restores_a_modified_file_and_leaves_the_others(tmp_path):
    project = project_with(tmp_path)
    sync_project(project, REGISTRY)
    (project / "Dockerfile").write_text(HEADER + "FROM scratch\n")
    (project / "README.md").write_text("mine\n")
    report = sync_project(project, REGISTRY)
    assert [(c.path, c.status) for c in report.differing] == [("Dockerfile", "updated")]
    assert (project / "Dockerfile").read_text() == PAYLOADS["web"]["Dockerfile"]
    assert (project / "README.md").read_text() == "mine\n"


def test_check_detects_a_modified_file_and_a_missing_file_and_changes_nothing(tmp_path):
    project = project_with(tmp_path)
    sync_project(project, REGISTRY)
    (project / "Dockerfile").write_text(HEADER + "FROM scratch\n")
    (project / "docker-compose.yml").unlink()
    snapshot = tree(project)
    report = sync_project(project, REGISTRY, check=True)
    assert not report.applied
    assert {(c.path, c.status) for c in report.differing} == {("Dockerfile", "differs"), ("docker-compose.yml", "missing")}
    assert tree(project) == snapshot


def test_check_reports_no_difference_after_a_sync(tmp_path):
    project = project_with(tmp_path)
    sync_project(project, REGISTRY)
    assert sync_project(project, REGISTRY, check=True).differing == ()


def test_only_the_packages_the_project_declares_are_synced(tmp_path):
    project = project_with(tmp_path, database=False)
    install(project, "db", PAYLOADS["db"])  # installed in node_modules but never declared
    report = sync_project(project, REGISTRY)
    assert {c.feature_id for c in report.changes} == {"web"}
    assert not (project / "apps").exists()


def test_an_older_installed_version_uses_its_own_payload_contract(tmp_path):
    registry = parse_registry(json.dumps({
        "schemaVersion": 1,
        "features": {"web": {
            "package": "@software-factory/web", "source": "packages/web", "version": "1.3.0",
            "requires": [], "libraries": [],
            "payload": ["Dockerfile", ".github/workflows/factory-image.yml"],
            "payloadIntroducedIn": {".github/workflows/factory-image.yml": "1.3.0"},
        }},
    }))
    project = tmp_path / "old-app"
    install(project, "web", {"Dockerfile": PAYLOADS["web"]["Dockerfile"]}, version="1.2.0")
    write_tree(project, {
        "package.json": json.dumps({"name": "old-app", "dependencies": {
            "@repo/web": "https://example.invalid/web-1.2.0.tgz"}}),
    })

    report = sync_project(project, registry)

    assert [(change.path, change.status) for change in report.changes] == [("Dockerfile", "added")]
    assert report.ignored == (), "the newer workflow file is not part of the installed 1.2.0 contract"


def test_a_dependency_declared_in_a_workspace_is_found_through_a_pnpm_symlink(tmp_path):
    project = tmp_path / "my-app"
    store = install(project, "web", PAYLOADS["web"], at="node_modules/.pnpm/web@1.0.0/node_modules/@software-factory")
    (project / "node_modules/@repo").mkdir(parents=True)
    os.symlink(store, project / "node_modules/@repo/web")
    write_tree(project, {
        "package.json": json.dumps({"name": "my-app", "private": True}),
        "apps/web/package.json": json.dumps({"name": "@repo/app", "dependencies": {"@repo/web": "https://example.invalid/pkg.tgz"}}),
        "apps/mobile/package.json": json.dumps({"name": "@repo/mobile", "dependencies": {"@repo/web": "https://example.invalid/pkg.tgz"}}),
    })
    packages, _ = installed_packages(project, REGISTRY)
    assert [p.feature_id for p in packages] == ["web"] and packages[0].declared_in == ("apps/mobile", "apps/web")
    assert {c.path for c in sync_project(project, REGISTRY).changes} == {"Dockerfile", "docker-compose.yml"}


def test_workspace_links_and_foreign_packages_under_the_alias_are_not_synced(tmp_path):
    project = project_with(tmp_path, web=False, database=False)
    manifest = json.loads((project / "package.json").read_text())
    manifest["dependencies"] |= {"@repo/web": "workspace:*", "@repo/db": "file:../my-db"}
    (project / "package.json").write_text(json.dumps(manifest))
    install(project, "web", PAYLOADS["web"])
    install(project, "db", PAYLOADS["db"], package_name="my-own-db")
    report = sync_project(project, REGISTRY)
    assert report.changes == () and not report.packages
    assert "'my-own-db', not @software-factory/db" in report.skipped[0]
    assert not (project / "Dockerfile").exists()


def test_a_declared_package_that_is_not_installed_is_an_error(tmp_path):
    project = project_with(tmp_path, database=False)
    manifest = json.loads((project / "package.json").read_text())
    manifest["dependencies"]["@repo/db"] = "https://example.invalid/db.tgz"
    (project / "package.json").write_text(json.dumps(manifest))
    with pytest.raises(SyncError, match="@repo/db is declared in ./package.json but not installed"):
        sync_project(project, REGISTRY)
    assert not (project / "Dockerfile").exists()


def test_a_package_missing_a_listed_payload_file_aborts_before_any_write(tmp_path):
    project = project_with(tmp_path)
    (project / "node_modules/@repo/db/payload/apps/web/drizzle.config.ts").unlink()
    with pytest.raises(SyncError, match="does not ship payload file apps/web/drizzle.config.ts"):
        sync_project(project, REGISTRY)
    assert not (project / "Dockerfile").exists()


def test_a_package_without_a_payload_folder_is_an_error(tmp_path):
    project = project_with(tmp_path, database=False)
    for path in (project / "node_modules/@repo/web/payload").rglob("*"):
        path.unlink() if path.is_file() else None
    (project / "node_modules/@repo/web/payload").rmdir()
    with pytest.raises(SyncError, match="ships no payload/ folder"):
        sync_project(project, REGISTRY)


def test_payload_files_the_registry_does_not_list_are_reported_and_not_copied(tmp_path):
    project = project_with(tmp_path, database=False)
    install(project, "web", {**PAYLOADS["web"], ".github/workflows/x.yml": "on: push\n"})
    report = sync_project(project, REGISTRY)
    assert report.ignored == ("@repo/web: .github/workflows/x.yml",)
    assert not (project / ".github").exists()


@pytest.mark.parametrize("path", ["../escape.txt", "/etc/passwd", "a//b", "a\\b", ""])
def test_registry_paths_that_leave_the_project_are_refused(tmp_path, path):
    registry = parse_registry(json.dumps({"features": {"web": {
        "package": "@software-factory/web", "version": "1.0.0", "payload": [path]}}}))
    project = project_with(tmp_path, database=False)
    with pytest.raises(SyncError, match="must stay inside the project"):
        sync_project(project, registry)


def test_a_symlinked_payload_file_is_not_followed(tmp_path):
    project = project_with(tmp_path, database=False)
    secret = tmp_path / "secret.txt"
    secret.write_text("secret\n")
    dockerfile = project / "node_modules/@repo/web/payload/Dockerfile"
    dockerfile.unlink()
    os.symlink(secret, dockerfile)
    with pytest.raises(SyncError, match="does not ship payload file Dockerfile"):
        sync_project(project, REGISTRY)


def test_a_symlinked_directory_in_the_project_cannot_redirect_a_write_outside_it(tmp_path):
    project = project_with(tmp_path, web=False)
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, project / "apps")
    with pytest.raises(SyncError, match="outside the project"):
        sync_project(project, REGISTRY)
    assert list(outside.iterdir()) == []


def test_two_packages_cannot_claim_the_same_path(tmp_path):
    registry = parse_registry(json.dumps({"features": {
        "web": {"package": "@software-factory/web", "version": "1.0.0", "payload": ["Dockerfile"]},
        "database": {"package": "@software-factory/db", "version": "1.0.0", "payload": ["Dockerfile"]}}}))
    project = project_with(tmp_path)
    install(project, "db", {"Dockerfile": "x\n"})
    with pytest.raises(SyncError, match="payload file of both"):
        sync_project(project, registry)


def test_two_workspaces_resolving_different_versions_are_an_error(tmp_path):
    project = tmp_path / "my-app"
    install(project, "web", PAYLOADS["web"], version="1.0.0", at="apps/a/node_modules/@repo")
    install(project, "web", PAYLOADS["web"], version="1.1.0", at="apps/b/node_modules/@repo")
    for app in ("a", "b"):
        write_tree(project, {f"apps/{app}/package.json": json.dumps({"dependencies": {"@repo/web": "https://example.invalid/w.tgz"}})})
    with pytest.raises(SyncError, match="installed at several versions"):
        sync_project(project, REGISTRY)


def test_the_installed_version_is_the_one_synced_even_when_the_registry_is_ahead(tmp_path):
    project = project_with(tmp_path, database=False)
    install(project, "web", {"Dockerfile": "old\n", "docker-compose.yml": "old\n"}, version="0.9.0")
    report = sync_project(project, REGISTRY)
    assert report.packages[0].version == "0.9.0" and report.packages[0].registry_version == "1.0.0"
    assert (project / "Dockerfile").read_text() == "old\n"


# --- command line ------------------------------------------------------------------------------------------------


@pytest.fixture
def template_dir(tmp_path, monkeypatch):
    directory = tmp_path / "template"
    write_tree(directory, {"features.json": json.dumps(REGISTRY_JSON)})
    monkeypatch.setenv("APP_TEMPLATE_DIR", str(directory))
    return directory


def test_cli_sync_prints_what_changed_and_exits_zero(tmp_path, template_dir, capsys):
    project = project_with(tmp_path)
    assert projects_main(["sync", "my-app", "--dir", str(project)]) == 0
    out = capsys.readouterr().out
    assert "Factory packages: web 1.0.0, database 1.0.0" in out
    assert "added" in out and "Dockerfile (web)" in out and "apps/web/drizzle.config.ts (database)" in out
    assert "Synced 3 of 3 payload files." in out
    assert projects_main(["sync", "my-app", "--dir", str(project)]) == 0
    assert "already match their package versions; nothing changed" in capsys.readouterr().out


def test_cli_check_exits_non_zero_on_a_difference_and_names_the_files(tmp_path, template_dir, capsys):
    project = project_with(tmp_path)
    assert projects_main(["sync", "my-app", "--dir", str(project), "--check"]) == 1
    out = capsys.readouterr().out
    assert out.count("missing") == 3 and "3 of 3 payload files differ" in out
    assert not (project / "Dockerfile").exists()
    projects_main(["sync", "my-app", "--dir", str(project)])
    capsys.readouterr()
    (project / "docker-compose.yml").write_text(HEADER + "edited\n")
    assert projects_main(["sync", "my-app", "--dir", str(project), "--check"]) == 1
    assert "differs     docker-compose.yml (web)" in capsys.readouterr().out
    projects_main(["sync", "my-app", "--dir", str(project)])
    capsys.readouterr()
    assert projects_main(["sync", "my-app", "--dir", str(project), "--check"]) == 0
    assert "All 3 payload files match their package versions." in capsys.readouterr().out


def test_cli_reports_errors_on_stderr_with_status_one(tmp_path, template_dir, capsys):
    project = project_with(tmp_path, database=False)
    manifest = json.loads((project / "package.json").read_text())
    manifest["dependencies"]["@repo/db"] = "https://example.invalid/db.tgz"
    (project / "package.json").write_text(json.dumps(manifest))
    assert projects_main(["sync", "my-app", "--dir", str(project)]) == 1
    assert "not installed" in capsys.readouterr().err
    assert projects_main(["sync", "my-app", "--dir", str(tmp_path / "missing")]) == 1
    assert "is not a directory" in capsys.readouterr().err


def test_cli_with_no_factory_packages_has_nothing_to_sync(tmp_path, template_dir, capsys):
    write_tree(tmp_path / "plain", {"package.json": json.dumps({"dependencies": {"next": "16.3.4"}})})
    assert projects_main(["sync", "my-app", "--dir", str(tmp_path / "plain"), "--check"]) == 0
    assert "no factory packages installed; nothing to sync" in capsys.readouterr().out


def test_sync_needs_no_credentials_and_refuses_an_invalid_repository_name(tmp_path, template_dir, monkeypatch, capsys):
    for name in ("GH_TOKEN", "GH_ORG_NAME"):
        monkeypatch.delenv(name, raising=False)
    project = project_with(tmp_path)
    assert projects_main(["sync", "my-app", "--dir", str(project)]) == 0
    assert projects_main(["sync", "../evil", "--dir", str(project)]) == 1


def test_checkout_defaults_to_the_repository_folder_then_the_current_directory(tmp_path):
    (tmp_path / "my-app").mkdir()
    assert resolve_checkout("my-app", None, tmp_path) == (tmp_path / "my-app").resolve()
    assert resolve_checkout("other", None, tmp_path) == tmp_path.resolve()
    assert resolve_checkout("my-app", "my-app", tmp_path) == (tmp_path / "my-app").resolve()
