"""The host-owned repository environment record store keeps only `env/<repo>/` rows (ADR 0180, ADR 0182)."""

from __future__ import annotations

import sqlite3

import pytest
from sandbox.config_store import ConfigStoreHTTPError, StoredFile
from sandbox.environment_records._record_store import ProjectRecordStore
from sandbox.factory_db import FactoryDatabase
from sandbox.factory_records._store import RECORD_TABLE

pytestmark = pytest.mark.slow_sandbox


def store(tmp_path) -> ProjectRecordStore:
    return ProjectRecordStore(FactoryDatabase(tmp_path / "factory.db"))


def test_read_write_and_compare_and_swap(tmp_path):
    records = store(tmp_path)
    assert records.read("env/my-app/default.env") is None

    created = records.write("env/my-app/default.env", b"one", "create")
    assert records.read("env/my-app/default.env").content == b"one"
    assert records.read("env/my-app/default.env").sha == created.sha

    with pytest.raises(ConfigStoreHTTPError) as collision:
        records.write("env/my-app/default.env", b"two", "create")
    assert collision.value.status == 409

    with pytest.raises(ConfigStoreHTTPError):
        records.write("env/my-app/default.env", b"two", "stale", expected_sha="wrong")

    records.write("env/my-app/default.env", b"two", "update", expected_sha=created.sha)
    assert records.read("env/my-app/default.env").content == b"two"


@pytest.mark.parametrize("path", [
    "caddy/default/Caddyfile",
    "../secret",
    "/env/my-app/default.env",
    "projects/my-app/features.yml",
    "projects/my-app/comparison.yml",
    "projects/my-app/vercel.yml",
    "env/my-app/features.yml",
    "env/my-app/comparison.yml",
    "env/my-app/vercel.yml",
])
def test_only_environment_paths_are_allowed(tmp_path, path):
    records = store(tmp_path)
    with pytest.raises(ValueError):
        records.read(path)
    with pytest.raises(ValueError):
        records.write(path, b"x", "create")
    with pytest.raises(ValueError):
        records.delete(path, "sha", "delete")
    with pytest.raises(ValueError):
        records.read_legacy(path)
    with pytest.raises(ValueError):
        records.delete_legacy(path, "sha", "delete")


def test_directory_listing_matches_the_old_store_shape(tmp_path):
    records = store(tmp_path)
    records.write("env/my-app/default.env", b"f", "create")
    records.write("env/my-app/staging.env", b"s", "create")
    records.write("env/other-app/default.env", b"f", "create")

    assert records.list_directory("env") == [
        {"name": "my-app", "type": "dir"},
        {"name": "other-app", "type": "dir"},
    ]
    assert records.list_directory("env/my-app") == [
        {"name": "default.env", "type": "file"},
        {"name": "staging.env", "type": "file"},
    ]


class FakeConfigStore:
    def __init__(self, files: dict[str, bytes]):
        self.files = {
            path: StoredFile(path, content, f"sha-{index}")
            for index, (path, content) in enumerate(files.items())
        }
        self.directories: dict[str, list[dict]] = {
            "projects": [{"name": "my-app", "type": "dir"}],
            "env": [{"name": "my-app", "type": "dir"}],
            "env/my-app": [
                {"name": "default.env", "type": "file"},
                {"name": "staging.env", "type": "file"},
                {"name": "env.map", "type": "file"},
            ],
        }

    def read(self, path):
        return self.files.get(path)

    def list_directory(self, path):
        return self.directories.get(path, [])


def test_import_copies_only_environment_ciphertext_and_never_overwrites_a_host_copy(tmp_path):
    records = store(tmp_path)
    records.write("env/my-app/default.env", b"host-copy", "create")

    config = FakeConfigStore({
        "projects/my-app/features.yml": b"features",
        "projects/my-app/comparison.yml": b"comparison",
        "projects/my-app/vercel.yml": b"vercel",
        "env/my-app/default.env": b"old-copy",
        "env/my-app/staging.env": b"SOPS_CIPHERTEXT",
        "env/my-app/env.map": b"default.env=.env\n",
    })

    report = records.import_from(config)
    assert report.imported == 2 and report.conflicts == ("env/my-app/default.env",)
    assert records.read("env/my-app/default.env").content == b"host-copy"
    assert records.read("env/my-app/staging.env").content == b"SOPS_CIPHERTEXT"
    assert records.read("env/my-app/env.map").content == b"default.env=.env\n"
    with records.database.read() as conn:
        paths = {row["path"] for row in conn.execute(f"SELECT path FROM {RECORD_TABLE}")}
    assert not any(path.startswith("projects/") for path in paths)


def test_existing_projects_rows_are_never_read_or_changed(tmp_path):
    database = FactoryDatabase(tmp_path / "factory.db")
    database.register_schema(RECORD_TABLE, """
        CREATE TABLE IF NOT EXISTS factory_project_records (
            path TEXT PRIMARY KEY,
            content BLOB NOT NULL,
            sha TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
    """)
    with database.transaction() as conn:
        for path in ("projects/my-app/features.yml", "projects/my-app/comparison.yml", "projects/my-app/vercel.yml"):
            conn.execute(
                f"INSERT INTO {RECORD_TABLE} (path, content, sha, updated_at) VALUES (?, ?, ?, ?)",
                (path, b"kept", "sha-kept", "2026-01-01T00:00:00+00:00"),
            )
    records = ProjectRecordStore(database)
    assert records.list_tree() == []
    assert records.list_directory("env") == []
    with pytest.raises(ValueError):
        records.read("projects/my-app/features.yml")
    with database.read() as conn:
        rows = conn.execute(f"SELECT path, content FROM {RECORD_TABLE} ORDER BY path").fetchall()
    assert [(row["path"], bytes(row["content"])) for row in rows] == [
        ("projects/my-app/comparison.yml", b"kept"),
        ("projects/my-app/features.yml", b"kept"),
        ("projects/my-app/vercel.yml", b"kept"),
    ]
