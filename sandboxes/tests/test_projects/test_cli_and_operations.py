"""Factory Project connect, retry, and automatic scaffolder enrollment behavior."""

from __future__ import annotations

import subprocess

import pytest

from sandbox.app_scaffolder import AppScaffoldResult, CloudWiringOptions
from sandbox.app_scaffolder._cloud import (
    GitHubPushResult,
    ensure_github_repo_and_push_details,
    wire_cloud_resources,
)
from sandbox.app_scaffolder._features import AdoptedFeature
from sandbox.app_scaffolder._release import TemplateRelease
from sandbox.app_scaffolder._verification import AppTemplateVerification
from sandbox.config_store import ConfigStoreError, StoredCommit, StoredFile
from sandbox.projects import InventoryReceipt, ProjectManifestStore, parse_manifest
from sandbox.projects._cli import main as projects_main
from sandbox.projects._github import RemoteProjectRevision, get_default_branch_revision
from sandbox.projects._manifest import FeatureConflictError
from sandbox.projects._operations import record_scaffold_project
from sandbox.projects._receipts import InventoryReceiptStore


class MemoryStore:
    def __init__(self):
        self.file = None
        self.calls = 0

    def read(self, path):
        return self.file

    def write(self, path, content, message, *, expected_sha=None):
        self.calls += 1
        self.file = StoredFile(path, content, f"sha-{self.calls}")
        return StoredCommit(path, f"sha-{self.calls}", f"commit-{self.calls}")


ENTRIES = {
    "web": {"version": "1.0.0", "verified_commit": "a" * 40},
    "database": {"version": "1.0.0", "verified_commit": "a" * 40},
}


def _scaffold_result(tmp_path, *features, release=True):
    return AppScaffoldResult(
        project_name="demo",
        project_dir=tmp_path / "demo",
        mobile_app=False,
        db=True,
        auth=False,
        skills=False,
        installed_deps=True,
        git_initialized=True,
        git_committed=True,
        reused_existing_git=False,
        template_dir=tmp_path,
        template_release=TemplateRelease("2.0.0", "app-template/v2.0.0", "c" * 40, "d" * 64) if release else None,
        template_release_error=None,
        git_commit="a" * 40,
        git_branch="main",
        features=tuple(AdoptedFeature(feature, "1.0.0") for feature in features),
    )


def test_new_github_repository_enrollment_writes_one_verified_entry_per_adopted_feature(
    tmp_path,
):
    remote = MemoryStore()
    result = record_scaffold_project(
        owner="factory-org",
        config_owner="factory-org",
        token="token",
        repo="new-app",
        created=True,
        feature_entries=ENTRIES,
        project_commit="a" * 40,
        default_branch="main",
        manifest_store=ProjectManifestStore(remote),
        receipt_store=InventoryReceiptStore(tmp_path),
    )
    assert result.registered and result.recorded_features == ("web", "database")
    features = parse_manifest(remote.file.content).features
    assert features == ENTRIES and "app-template" not in features


def test_created_repo_is_connected_empty_if_release_verification_did_not_pass(tmp_path):
    remote = MemoryStore()
    result = record_scaffold_project(
        owner="factory-org",
        config_owner="factory-org",
        token="token",
        repo="new-app",
        created=True,
        feature_entries=None,
        project_commit=None,
        default_branch="main",
        manifest_store=ProjectManifestStore(remote),
        receipt_store=InventoryReceiptStore(tmp_path),
    )
    assert result.registered and result.recorded_features == ()
    assert parse_manifest(remote.file.content).features == {}


def test_existing_unconnected_repository_is_not_enrolled_implicitly(tmp_path):
    remote = MemoryStore()
    result = record_scaffold_project(
        owner="factory-org",
        config_owner="factory-org",
        token="token",
        repo="existing",
        created=False,
        feature_entries=ENTRIES,
        project_commit="a" * 40,
        default_branch="main",
        manifest_store=ProjectManifestStore(remote),
        receipt_store=InventoryReceiptStore(tmp_path),
    )
    assert result.registered is False
    assert "connect first" in result.skipped_reason
    assert remote.file is None


def test_connect_command_creates_empty_manifest_for_one_repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "secret")
    monkeypatch.setenv("GH_ORG_NAME", "factory-org")
    remote_store = MemoryStore()
    monkeypatch.setattr(
        "sandbox.projects._cli.get_default_branch_revision",
        lambda *a, **k: RemoteProjectRevision("main", "a" * 40),
    )
    monkeypatch.setattr(
        "sandbox.projects._cli.ProjectManifestStore",
        lambda _store: ProjectManifestStore(remote_store),
    )
    receipts = InventoryReceiptStore(tmp_path / "retry")
    status = projects_main(["connect", "sample"], receipt_store=receipts)
    assert status == 0
    assert parse_manifest(remote_store.file.content).features == {}


def test_retry_checks_remote_revision_then_applies_and_removes_receipt(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "secret")
    monkeypatch.setenv("GH_ORG_NAME", "factory-org")
    remote_store = MemoryStore()
    manifests = ProjectManifestStore(remote_store)
    manifests.register("sample")
    receipts = InventoryReceiptStore(tmp_path / "retry")
    receipt = InventoryReceipt.create(
        owner="factory-org",
        repo="sample",
        feature_id="app-template",
        entry={"version": "1.0.0", "verified_commit": "a" * 40},
        expected_feature=None,
        project_commit="a" * 40,
        default_branch="main",
    )
    receipts.save(receipt)
    monkeypatch.setattr(
        "sandbox.projects._cli.get_default_branch_revision",
        lambda *a, **k: RemoteProjectRevision("main", "a" * 40),
    )
    monkeypatch.setattr(
        "sandbox.projects._cli.ProjectManifestStore",
        lambda _store: ProjectManifestStore(remote_store),
    )
    assert projects_main(["retry", receipt.receipt_id], receipt_store=receipts) == 0
    assert parse_manifest(remote_store.file.content).features["app-template"]["version"] == "1.0.0"
    assert not (receipts.directory / f"{receipt.receipt_id}.json").exists()


def test_retry_refuses_a_changed_default_branch(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "secret")
    monkeypatch.setenv("GH_ORG_NAME", "factory-org")
    receipts = InventoryReceiptStore(tmp_path / "retry")
    receipt = InventoryReceipt.create(
        owner="factory-org",
        repo="sample",
        feature_id="app-template",
        entry={"version": "1.0.0", "verified_commit": "a" * 40},
        expected_feature=None,
        project_commit="a" * 40,
        default_branch="main",
    )
    receipts.save(receipt)
    monkeypatch.setattr(
        "sandbox.projects._cli.get_default_branch_revision",
        lambda *a, **k: RemoteProjectRevision("main", "b" * 40),
    )
    assert projects_main(["retry", receipt.receipt_id], receipt_store=receipts) == 1
    assert (receipts.directory / f"{receipt.receipt_id}.json").exists()


def test_default_branch_revision_reads_branch_head_with_encoded_path():
    calls = []

    def request(method, path, token):
        calls.append(path)
        if path.endswith("/repos/org/repo"):
            return 200, {"default_branch": "release/candidate"}
        return 200, {"sha": "b" * 40}

    state = get_default_branch_revision("org", "repo", "token", request=request)
    assert state.default_branch == "release/candidate"
    assert state.commit_sha == "b" * 40
    assert calls[-1].endswith("/commits/release%2Fcandidate")


def test_scaffolder_records_local_features_but_defers_database_and_auth_to_staging_verification(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "secret")
    monkeypatch.setenv("GH_ORG_NAME", "factory-org")
    remote = MemoryStore()
    project_dir = tmp_path / "demo"
    project_dir.mkdir()
    pushed = GitHubPushResult("factory-org/demo", True, "main", "main", "a" * 40, "a" * 40)
    result = wire_cloud_resources(
        "demo",
        project_dir,
        CloudWiringOptions(github=True),
        scaffold_result=_scaffold_result(tmp_path, "web", "database", "auth"),
        verification=AppTemplateVerification(True, ("passed",)),
        repo_root=tmp_path,
        github_fn=lambda *a, **k: pushed,
        manifest_store=ProjectManifestStore(remote),
        receipt_store=InventoryReceiptStore(tmp_path / "retry"),
    )
    assert result.github_repo_created and result.project_registered
    assert result.recorded_features == ("web",)
    assert result.pending_features == ("database", "auth")
    features = parse_manifest(remote.file.content).features
    assert features == {"web": ENTRIES["web"]}, "a build cannot verify the staging database connection"
    assert "app-template" not in features


def test_scaffolder_connects_new_repo_but_leaves_unverified_template_unrecorded(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "secret")
    monkeypatch.setenv("GH_ORG_NAME", "factory-org")
    remote = MemoryStore()
    project_dir = tmp_path / "demo"
    project_dir.mkdir()
    pushed = GitHubPushResult("factory-org/demo", True, "main", "main", "a" * 40, "b" * 40)
    result = wire_cloud_resources(
        "demo",
        project_dir,
        CloudWiringOptions(github=True),
        scaffold_result=_scaffold_result(tmp_path, "web", "database"),
        verification=AppTemplateVerification(True, ("passed",)),
        repo_root=tmp_path,
        github_fn=lambda *a, **k: pushed,
        manifest_store=ProjectManifestStore(remote),
        receipt_store=InventoryReceiptStore(tmp_path / "retry"),
    )
    assert result.project_registered and not result.recorded_features
    assert parse_manifest(remote.file.content).features == {}


def test_scaffolder_records_a_package_less_feature_only_when_its_presence_markers_exist(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "secret")
    monkeypatch.setenv("GH_ORG_NAME", "factory-org")
    remote = MemoryStore()
    project_dir = tmp_path / "demo"
    project_dir.mkdir()
    pushed = GitHubPushResult("factory-org/demo", True, "main", "main", "a" * 40, "a" * 40)
    result = wire_cloud_resources(
        "demo",
        project_dir,
        CloudWiringOptions(github=True),
        scaffold_result=_scaffold_result(tmp_path, "web", "mobile"),
        verification=AppTemplateVerification(True, ("passed",)),
        repo_root=tmp_path,
        github_fn=lambda *a, **k: pushed,
        manifest_store=ProjectManifestStore(remote),
        receipt_store=InventoryReceiptStore(tmp_path / "retry"),
    )
    assert result.recorded_features == ("web",)
    assert "mobile" not in parse_manifest(remote.file.content).features


def test_resuming_registers_an_existing_pushed_repository_with_its_verified_features(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "secret")
    monkeypatch.setenv("GH_ORG_NAME", "factory-org")
    remote = MemoryStore()
    project_dir = tmp_path / "demo"
    project_dir.mkdir()
    pushed = GitHubPushResult("factory-org/demo", False, "main", "main", "a" * 40, "a" * 40)
    result = wire_cloud_resources(
        "demo",
        project_dir,
        CloudWiringOptions(github=True),
        scaffold_result=_scaffold_result(tmp_path, "web", "database", "auth"),
        verification=AppTemplateVerification(True, ("passed",)),
        repo_root=tmp_path,
        github_fn=lambda *a, **k: pushed,
        manifest_store=ProjectManifestStore(remote),
        receipt_store=InventoryReceiptStore(tmp_path / "retry"),
        resuming=True,
    )
    assert result.project_registered and result.recorded_features == ("web",)
    assert parse_manifest(remote.file.content).features == {"web": ENTRIES["web"]}


def test_new_repository_push_targets_github_default_branch(tmp_path, monkeypatch):
    project = tmp_path / "repo"
    project.mkdir()
    subprocess.run(
        ["git", "-C", str(project), "init", "-b", "main"],
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "-C", str(project), "config", "user.name", "Test"], check=True)
    subprocess.run(
        ["git", "-C", str(project), "config", "user.email", "test@example.com"],
        check=True,
    )
    (project / "README.md").write_text("repo\n")
    subprocess.run(["git", "-C", str(project), "add", "README.md"], check=True)
    subprocess.run(
        ["git", "-C", str(project), "commit", "-m", "initial"],
        check=True,
        capture_output=True,
    )
    head = subprocess.run(
        ["git", "-C", str(project), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    api_calls = []

    def api(method, path, token, payload):
        api_calls.append((method, path))
        if method == "GET" and path == "/repos/factory-org/new-app":
            return 404, {"message": "Not Found"}
        if method == "POST":
            return 201, {
                "full_name": "factory-org/new-app",
                "clone_url": "https://github.com/factory-org/new-app.git",
                "default_branch": "develop",
            }
        return 200, {"sha": head}

    monkeypatch.setattr(
        "sandbox.app_scaffolder._github.push_git_branch",
        lambda *a, **k: api_calls.append(("PUSH", k.get("target_branch"))),
    )
    pushed = ensure_github_repo_and_push_details(
        project,
        "factory-org",
        "new-app",
        gh_token="token",
        api_fn=api,
    )
    assert pushed.created and pushed.branch == pushed.default_branch == "develop"
    assert pushed.project_commit == pushed.default_branch_commit == head
    assert ("PUSH", "develop") in api_calls


def test_failed_manifest_write_saves_receipt_for_inventory_only_retry(tmp_path):
    class FlakyStore(MemoryStore):
        def write(self, path, content, message, *, expected_sha=None):
            if self.calls == 0:
                self.calls += 1
                raise ConfigStoreError("config temporarily unavailable")
            return super().write(path, content, message, expected_sha=expected_sha)

    remote = FlakyStore()
    manifests = ProjectManifestStore(remote)
    receipts = InventoryReceiptStore(tmp_path / "retry")
    result = record_scaffold_project(
        owner="factory-org",
        config_owner="factory-org",
        token="token",
        repo="new-app",
        created=True,
        feature_entries=ENTRIES,
        project_commit="a" * 40,
        default_branch="main",
        manifest_store=manifests,
        receipt_store=receipts,
    )
    assert result.receipt_id
    receipt = receipts.load(result.receipt_id)
    assert receipt.entries == ENTRIES, "one receipt retries every adopted feature"
    manifests.apply_receipt_entries(receipt.repo, receipt.entries, receipt.expected_entries)
    assert parse_manifest(remote.file.content).features == ENTRIES
    assert remote.calls == 3  # the failed registration, the registration, the one write for all features


def test_features_are_recorded_in_one_write_and_a_legacy_entry_is_left_for_migration(
    tmp_path,
):
    remote = MemoryStore()
    manifests = ProjectManifestStore(remote)
    legacy = {"version": "1.0.0", "verified_commit": "c" * 40}
    manifests.register("old-app", initial_feature=("app-template", legacy))
    writes_before = remote.calls
    result = record_scaffold_project(
        owner="factory-org",
        config_owner="factory-org",
        token="token",
        repo="old-app",
        created=False,
        feature_entries=ENTRIES,
        project_commit="a" * 40,
        default_branch="main",
        manifest_store=manifests,
        receipt_store=InventoryReceiptStore(tmp_path),
    )
    assert result.recorded_features == ("web", "database")
    assert remote.calls == writes_before + 1
    features = parse_manifest(remote.file.content).features
    assert features["app-template"] == legacy, "migrate-manifests translates it; create-app never edits it"
    assert "migrate-manifests" in result.notice


def test_a_feature_changed_after_the_operation_began_is_a_conflict_and_nothing_is_written():
    remote = MemoryStore()
    manifests = ProjectManifestStore(remote)
    manifests.register(
        "old-app",
        initial_feature=("web", {"version": "1.0.0", "verified_commit": "d" * 40}),
    )
    writes_before = remote.calls
    with pytest.raises(FeatureConflictError, match="web"):
        manifests.set_features("old-app", ENTRIES, expected={"web": None, "database": None})
    assert remote.calls == writes_before
    assert parse_manifest(remote.file.content).features["web"]["verified_commit"] == "d" * 40
