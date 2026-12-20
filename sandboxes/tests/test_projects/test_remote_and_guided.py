"""The guided skill's preview command, and the remote record client."""

from __future__ import annotations

import base64
from types import SimpleNamespace

from sandbox.factory_db import FactoryDatabase
from sandbox.projects import _adopt_cli
from sandbox.projects._manifest import ProjectManifestStore
from sandbox.projects._record_store import ProjectRecordStore
from sandbox.projects._remote_store import RemoteProjectRecordStore


def test_remote_record_store_round_trips_through_json(tmp_path):
    calls: list[tuple[str, str, dict | None]] = []

    def request(method, url, payload):
        calls.append((method, url, payload))
        if method == "GET" and url.endswith("/projects/my-app/features.yml"):
            return 200, {
                "path": "projects/my-app/features.yml",
                "sha": "v1",
                "content": base64.b64encode(b"features").decode("ascii"),
            }
        if method == "PUT":
            return 200, {"path": "projects/my-app/features.yml", "sha": "v2", "size": 5}
        if method == "GET" and "/api/project-records?" in url:
            return 200, {"entries": [{"name": "my-app", "type": "dir"}]}
        return 404, {"message": "missing"}

    store = RemoteProjectRecordStore(
        "https://factory.example", "u", "p", request=request
    )
    assert store.read("projects/my-app/features.yml").content == b"features"
    written = store.write(
        "projects/my-app/features.yml", b"hello", "write", expected_sha="v1"
    )
    assert written.sha == "v2"
    assert store.list_directory("projects") == [{"name": "my-app", "type": "dir"}]
    assert calls[-1][0] == "GET"


def test_the_remote_store_prefers_the_launch_scoped_token(monkeypatch):
    from sandbox.projects import _remote_store

    monkeypatch.setattr(
        _remote_store,
        "_environment",
        lambda: {
            "MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example",
            "FACTORY_API_TOKEN": "abc.def",
            "WEB_UI_USERNAME": "operator",
            "WEB_UI_PASSWORD": "private-password",
        },
    )
    store = _remote_store.open_project_record_store()
    assert store.token == "abc.def"
    assert store.username == "" and store.password == ""


def test_preview_shows_the_exact_text_and_sha256(tmp_path, monkeypatch):
    records = ProjectRecordStore(FactoryDatabase(tmp_path / "factory.db"))
    ProjectManifestStore(records).register("my-app")
    monkeypatch.setattr(_adopt_cli, "open_project_record_store", lambda: records)

    preview_args = SimpleNamespace(
        repo="my-app",
        features=["database"],
        signup_emails=[],
        signup_open=None,
        json=True,
    )
    assert _adopt_cli.run_preview(preview_args, "example-org", "token") == 0
    plan, exact_text, sha, resources = _adopt_cli._local_preview(
        "my-app",
        _adopt_cli._payload(preview_args),
        "example-org",
    )
    assert list(plan.all_features) == ["web", "database"]
    assert "database" in exact_text
    assert len(sha) == 64
    assert resources
