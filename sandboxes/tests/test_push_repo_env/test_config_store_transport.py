"""Environment transport used by the repository environment push CLI."""

from __future__ import annotations

from sandbox.factory_db import FactoryDatabase
from sandbox.environment_records._record_store import ProjectRecordStore
from scripts.push_repo_env import write_project_record


def test_write_project_record_writes_the_project_store(tmp_path):
    records = ProjectRecordStore(FactoryDatabase(tmp_path / "factory.db"))
    sha = write_project_record(
        owner="sFactory0",
        env_repo="config",
        path="env/my-app/default.env",
        content_bytes=b"SOPS_CIPHERTEXT",
        token="ghp_test",
        store=records,
    )
    assert sha == records.read("env/my-app/default.env").sha
    assert records.read("env/my-app/default.env").content == b"SOPS_CIPHERTEXT"

    replaced = write_project_record(
        owner="sFactory0",
        env_repo="config",
        path="env/my-app/default.env",
        content_bytes=b"NEW_CIPHERTEXT",
        token="ghp_test",
        store=records,
    )
    assert replaced == records.read("env/my-app/default.env").sha
