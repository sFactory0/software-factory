"""A scaffolded project is clean for `projects detect` and `projects sync --check` (acceptance of #209)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from projects_support import MemoryConfigStore, install_scaffold_packages

from sandbox.app_scaffolder import AppScaffoldRequest, scaffold_app
from sandbox.projects import ProjectManifestStore
from sandbox.projects._commands import detect_project
from sandbox.projects._github import RemoteProjectRevision
from sandbox.projects._operations import record_scaffold_project
from sandbox.projects._receipts import InventoryReceiptStore
from sandbox.projects._registry import load_registry
from sandbox.projects._sync import sync_project

ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = ROOT / "app-template"
REGISTRY = load_registry(TEMPLATE)
SHA = "a" * 40

OPTIONS = [
    pytest.param(dict(db=False, auth=False, mobile_app=False, skills=False), id="web-only"),
    pytest.param(dict(db=True, auth=False, mobile_app=False, skills=False), id="database"),
    pytest.param(dict(db=True, auth=True, mobile_app=True, skills=True), id="full-stack"),
]


@pytest.fixture
def scaffold(tmp_path: Path, app_template: Path):
    def create(tmp_name: str, options: dict):
        return scaffold_app(AppScaffoldRequest(
            project_name="my-app", project_dir=tmp_path / tmp_name, install=False, git=False,
            template_dir=app_template, skills_source_dir=ROOT, **options,
        ))

    return create


def record(result, tmp_path: Path) -> ProjectManifestStore:
    manifests = ProjectManifestStore(MemoryConfigStore())
    entries = {item.feature_id: {"version": item.version, "verified_commit": SHA} for item in result.features}
    recorded = record_scaffold_project(
        owner="org", config_owner="org", token="t", repo="my-app", created=True, feature_entries=entries,
        project_commit=SHA, default_branch="main", manifest_store=manifests, receipt_store=InventoryReceiptStore(tmp_path / "r"),
    )
    assert recorded.recorded_features == tuple(entries)
    return manifests


@pytest.mark.parametrize("options", OPTIONS)
def test_detect_reports_the_scaffold_clean_against_the_manifest_the_scaffolder_records(scaffold, tmp_path, options):
    result = scaffold("project", options)
    manifests = record(result, tmp_path)
    report = detect_project(
        owner="org", repo="my-app", revision=RemoteProjectRevision("main", SHA), manifests=manifests, registry=REGISTRY,
        fetch=lambda commit, destination: shutil.copytree(result.project_dir, destination, dirs_exist_ok=True),
    )
    assert report.connected
    assert {item["feature"] for item in report.adopted} == {item.feature_id for item in result.features}
    assert report.stale == () and report.behind == () and report.unrecognized_libraries == ()
    assert report.legacy_entries == () and report.unknown_entries == ()
    assert all(service.adopted for service in report.services), "every service the code uses is adopted"
    evidenced = {service.feature for service in report.services}
    assert evidenced == ({"database"} if options["db"] else set()) | ({"auth"} if options["auth"] else set())


@pytest.mark.parametrize("options", OPTIONS)
def test_sync_check_is_clean_for_the_scaffold_and_detects_a_later_edit(scaffold, options):
    result = scaffold("project", options)
    install_scaffold_packages(result.project_dir, REGISTRY, TEMPLATE)
    report = sync_project(result.project_dir, REGISTRY, check=True)
    assert report.differing == ()
    assert {package.feature_id for package in report.packages} == {
        item.feature_id for item in result.features if REGISTRY.features[item.feature_id].package
    }
    (result.project_dir / "Dockerfile").write_text("# Factory-owned, edited\n", encoding="utf-8")
    assert [change.path for change in sync_project(result.project_dir, REGISTRY, check=True).differing] == ["Dockerfile"]
