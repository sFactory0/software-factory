"""The Factory Config Store on the Factory Host: root, compare-and-swap, one-time import, operator-only API (ADR 0211)."""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient

from sandbox.config_store import ConfigStoreHTTPError, StoredFile
from sandbox.factory_db import FactoryDatabase
from sandbox.factory_records import CONFIG_ROOTS, KNOWN_HOSTS_PATH, ConfigRecordStore
from sandbox.environment_records._record_store import ProjectRecordStore
from sandbox.web import app

pytestmark = pytest.mark.slow_sandbox


class FakeConfigRepository:
    """The old GitHub config repository as the one-time import reads it."""

    def __init__(self, files: dict[str, bytes], listings: dict[str, list[dict]]):
        self.files, self.listings = files, listings

    def list_directory(self, path: str) -> list[dict]:
        return list(self.listings.get(path, []))

    def read(self, path: str) -> StoredFile | None:
        content = self.files.get(path)
        return None if content is None else StoredFile(path, content, "github-sha")


@pytest.fixture
def database(tmp_path) -> FactoryDatabase:
    return FactoryDatabase(tmp_path / "factory.db")


@pytest.fixture
def config(database) -> ConfigRecordStore:
    return ConfigRecordStore(database)


def test_the_factory_config_store_is_limited_to_the_pinned_host_key(database, config):
    records = ProjectRecordStore(database)
    config.write(KNOWN_HOSTS_PATH, b"pin", "add")
    records.write("env/app/default.env", b"ciphertext", "create")

    assert CONFIG_ROOTS == ("factory-host",)
    assert config.roots == ("factory-host",)
    assert [entry["path"] for entry in config.list_tree()] == [KNOWN_HOSTS_PATH]
    assert [entry["path"] for entry in records.list_tree()] == ["env/app/default.env"]
    assert config.list_directory("factory-host") == [{"name": "known_hosts", "type": "file"}]
    assert records.list_directory("env") == [{"name": "app", "type": "dir"}]


@pytest.mark.parametrize("path", [
    "raw/note.md", "projects/app/features.yml", "env/app/default.env", "../factory-host/x",
    "factory-host/../x", "/factory-host/x", "factory-host",
])
def test_paths_outside_the_config_roots_are_refused(config, path):
    with pytest.raises(ValueError):
        config.write(path, b"x", "add")


def test_compare_and_swap_refuses_a_second_create_a_stale_write_and_a_stale_delete(config):
    first = config.write(KNOWN_HOSTS_PATH, b"one", "add")
    with pytest.raises(ConfigStoreHTTPError) as exists:
        config.write(KNOWN_HOSTS_PATH, b"two", "add")
    assert exists.value.status == 409
    with pytest.raises(ConfigStoreHTTPError):
        config.write(KNOWN_HOSTS_PATH, b"two", "update", expected_sha="not-the-sha")
    config.write(KNOWN_HOSTS_PATH, b"two", "update", expected_sha=first.sha)
    with pytest.raises(ConfigStoreHTTPError):
        config.delete(KNOWN_HOSTS_PATH, first.sha, "delete")
    assert config.read(KNOWN_HOSTS_PATH).content == b"two"


def test_one_time_import_copies_only_the_pin_then_reports_conflicts(config):
    github = FakeConfigRepository(
        files={
            "raw/a.md": b"alpha",
            "raw/b.md": b"bravo",
            KNOWN_HOSTS_PATH: b"host line\n",
        },
        listings={"raw": [{"name": "a.md", "type": "file"}, {"name": "b.md", "type": "file"}]},
    )
    first = config.import_from(github)
    assert (first.imported, first.skipped, first.conflicts) == (1, 0, ())
    assert config.read(KNOWN_HOSTS_PATH).content == b"host line\n"
    assert [entry["path"] for entry in config.list_tree()] == [KNOWN_HOSTS_PATH]

    again = config.import_from(github)
    assert (again.imported, again.skipped, again.conflicts) == (0, 1, ())

    config.write(KNOWN_HOSTS_PATH, b"edited on the host", "edit", expected_sha=config.read(KNOWN_HOSTS_PATH).sha)
    github.files[KNOWN_HOSTS_PATH] = b"changed in GitHub"
    conflicted = config.import_from(github)
    assert conflicted.conflicts == (KNOWN_HOSTS_PATH,)
    assert config.read(KNOWN_HOSTS_PATH).content == b"edited on the host"


@pytest.fixture
def operator(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    token = base64.b64encode(b"operator:private-password").decode("ascii")
    return TestClient(app, headers={"Authorization": f"Basic {token}"})


def test_the_config_api_round_trips_a_pin_for_the_operator(operator):
    content = base64.b64encode(b"host line\n").decode("ascii")
    created = operator.put(f"/api/config-records/{KNOWN_HOSTS_PATH}", json={"content": content})
    assert created.status_code == 200, created.text
    sha = created.json()["sha"]

    listed = operator.get("/api/config-records", params={"directory": "factory-host"})
    assert listed.json() == {"entries": [{"name": "known_hosts", "type": "file"}]}
    read = operator.get(f"/api/config-records/{KNOWN_HOSTS_PATH}")
    assert base64.b64decode(read.json()["content"]) == b"host line\n"

    stale = operator.put(f"/api/config-records/{KNOWN_HOSTS_PATH}", json={"content": content, "expected_sha": "old"})
    assert stale.status_code == 409
    assert operator.request("DELETE", f"/api/config-records/{KNOWN_HOSTS_PATH}", json={"expected_sha": sha}).status_code == 204
    assert operator.get(f"/api/config-records/{KNOWN_HOSTS_PATH}").status_code == 404


def test_the_config_api_refuses_paths_outside_its_roots(operator):
    content = base64.b64encode(b"x").decode("ascii")
    response = operator.put("/api/config-records/projects/app/features.yml", json={"content": content})
    assert response.status_code == 400
    response = operator.put("/api/config-records/raw/note.md", json={"content": content})
    assert response.status_code == 400
    assert operator.get("/api/config-records", params={"directory": "env"}).status_code == 400
    assert operator.get("/api/config-records", params={"directory": "raw"}).status_code == 400


def test_the_config_api_needs_operator_credentials(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    anonymous = TestClient(app)
    assert anonymous.get("/api/config-records", params={"directory": "factory-host"}).status_code == 401
