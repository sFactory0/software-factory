"""Project Feature Manifest schema, conditional writes and receipt persistence."""

from __future__ import annotations

import pytest
from sandbox.config_store import ConfigStoreHTTPError, StoredCommit, StoredFile
from sandbox.projects import (
    FeatureConflictError,
    InventoryReceipt,
    InventoryReceiptStore,
    ProjectManifestError,
    ProjectManifestStore,
    parse_manifest,
    serialize_manifest,
)


class MemoryStore:
    def __init__(self):
        self.file: StoredFile | None = None
        self.writes = 0
        self.on_conflict = None
        self.before_write = None

    def read(self, path):
        return self.file

    def write(self, path, content, message, *, expected_sha=None):
        if self.before_write:
            self.before_write(self)
            self.before_write = None
        if self.file and expected_sha != self.file.sha:
            if self.on_conflict:
                self.on_conflict(self)
                self.on_conflict = None
            raise ConfigStoreHTTPError(409, {"message": "sha mismatch"}, path)
        if self.file is None and expected_sha is not None:
            raise ConfigStoreHTTPError(409, {"message": "missing"}, path)
        self.writes += 1
        sha = f"file-{self.writes}"
        self.file = StoredFile(path, content, sha)
        return StoredCommit(path, sha, f"commit-{self.writes}")


APP_TEMPLATE = {"version": "1.0.0", "verified_commit": "a" * 40}


def test_schema_round_trip_preserves_feature_entries_and_yaml_types():
    manifest = parse_manifest(serialize_manifest({"app-template": APP_TEMPLATE, "auth": {"enabled": True}}))
    assert manifest.schema_version == 1
    assert manifest.features == {"app-template": APP_TEMPLATE, "auth": {"enabled": True}}


@pytest.mark.parametrize("content", [
    b"features: {}\n",
    b"schema_version: 2\nfeatures: {}\n",
    b"schema_version: true\nfeatures: {}\n",
    b"schema_version: 1\nfeatures: []\n",
    b"schema_version: 1\nfeatures:\n  app-template:\n    version: latest\n    verified_commit: abc\n",
])
def test_schema_rejects_unknown_or_incomplete_manifest(content):
    with pytest.raises(ProjectManifestError):
        parse_manifest(content)


def test_project_registration_creates_empty_inventory_and_is_idempotent():
    remote = MemoryStore()
    manifests = ProjectManifestStore(remote)
    manifests.register("my-app")
    manifests.register("my-app")
    stored, parsed = manifests.read("my-app")
    assert remote.writes == 1
    assert stored.path == "projects/my-app/features.yml"
    assert parsed.features == {}


def test_feature_write_merges_independent_concurrent_manifest_updates():
    remote = MemoryStore()
    manifests = ProjectManifestStore(remote)
    manifests.register("my-app")

    def add_auth(store):
        before = parse_manifest(store.file.content)
        store.writes += 1
        store.file = StoredFile(
            store.file.path,
            serialize_manifest({**before.features, "auth": {"enabled": True}}),
            f"file-{store.writes}",
        )

    remote.before_write = add_auth
    manifests.set_feature("my-app", "app-template", APP_TEMPLATE, expected_value=None)
    _, parsed = manifests.read("my-app")
    assert parsed.features == {"auth": {"enabled": True}, "app-template": APP_TEMPLATE}


def test_feature_write_rejects_a_concurrent_edit_to_the_same_feature():
    remote = MemoryStore()
    manifests = ProjectManifestStore(remote)
    manifests.register("my-app")

    def add_other_template(store):
        store.writes += 1
        store.file = StoredFile(
            store.file.path,
            serialize_manifest({"app-template": {"version": "1.0.1", "verified_commit": "b" * 40}}),
            f"file-{store.writes}",
        )

    remote.before_write = add_other_template
    with pytest.raises(FeatureConflictError):
        manifests.set_feature("my-app", "app-template", APP_TEMPLATE, expected_value=None)


def test_receipt_is_private_and_keeps_only_non_secret_retry_state(tmp_path):
    receipts = InventoryReceiptStore(tmp_path / "state")
    receipt = InventoryReceipt.create(
        owner="org", repo="repo", feature_id="app-template", entry=APP_TEMPLATE,
        expected_feature=None, project_commit="a" * 40, default_branch="main",
    )
    receipts.save(receipt)
    path = tmp_path / "state" / f"{receipt.receipt_id}.json"
    assert path.stat().st_mode & 0o777 == 0o600
    assert receipts.load(receipt.receipt_id) == receipt
    assert "token" not in path.read_text()
    receipts.remove(receipt.receipt_id)
    assert not path.exists()
