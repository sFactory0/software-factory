"""Environment transport used by the repository environment push CLI."""

from __future__ import annotations

from sandbox.factory_db import FactoryDatabase
from sandbox.projects._record_store import ProjectRecordStore
from scripts.push_repo_env import commit_to_env_store


def test_commit_to_env_store_writes_the_project_store(tmp_path):
    records = ProjectRecordStore(FactoryDatabase(tmp_path / "factory.db"))
    sha = commit_to_env_store(
        owner="sFactory0",
        env_repo="config",
        path="env/my-app/default.env",
        content_bytes=b"SOPS_CIPHERTEXT",
        token="ghp_test",
        store=records,
    )
    assert sha == records.read("env/my-app/default.env").sha
    assert records.read("env/my-app/default.env").content == b"SOPS_CIPHERTEXT"

    replaced = commit_to_env_store(
        owner="sFactory0",
        env_repo="config",
        path="env/my-app/default.env",
        content_bytes=b"NEW_CIPHERTEXT",
        token="ghp_test",
        store=records,
    )
    assert replaced == records.read("env/my-app/default.env").sha
