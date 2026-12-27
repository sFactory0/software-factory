"""The remote environment record client keeps the local store's contract over HTTP."""

from __future__ import annotations

import base64

import pytest
from sandbox.config_store import ConfigStoreError, ConfigStoreHTTPError
from sandbox.environment_records._remote_store import RemoteProjectRecordStore


def client(handler):
    calls: list[tuple[str, str, dict | None]] = []

    def request(method, url, payload):
        calls.append((method, url, payload))
        return handler(method, url, payload)

    return RemoteProjectRecordStore("https://factory.invalid", token="token", request=request), calls


def test_read_write_delete_list_tree_and_bundle_roundtrip():
    encoded = base64.b64encode(b"A=1\n").decode("ascii")

    def handler(method, url, payload):
        if method == "GET" and url.endswith("/env/app/default.env"):
            return 200, {"path": "env/app/default.env", "sha": "sha-1", "content": encoded}
        if method == "PUT":
            return 200, {"path": "env/app/default.env", "sha": "sha-2", "size": 4}
        if method == "DELETE":
            return 204, {}
        if method == "GET" and "/bundle?" in url:
            return 200, {
                "env_map_content": "default.env=.env\n",
                "mappings": [["default.env", ".env"]],
                "files": {"default.env": encoded},
                "git_identity": {"GIT_AUTHOR_NAME": "A"},
            }
        return 200, {"entries": []}

    store, calls = client(handler)
    stored = store.read("env/app/default.env")
    assert stored is not None and stored.content == b"A=1\n" and stored.sha == "sha-1"
    written = store.write("env/app/default.env", b"A=2\n", "message", expected_sha="sha-1")
    assert written.sha == "sha-2"
    store.delete("env/app/default.env", "sha-2", "message")
    assert store.list_directory("env") == []
    assert store.list_tree() == []
    bundle = store.read_bundle("app")
    assert bundle["files"] == {"default.env": "A=1\n"}
    assert bundle["mappings"] == [("default.env", ".env")]
    assert ("GET", "https://factory.invalid/api/project-records/bundle?repository=app", None) in calls


def test_missing_records_return_none_and_conflicts_raise():
    def handler(method, url, payload):
        return 404, {"detail": "missing"}

    store, _ = client(handler)
    assert store.read("env/app/default.env") is None
    assert store.read_bundle("app") is None

    def conflict(method, url, payload):
        return 409, {"detail": "changed"}

    store, _ = client(conflict)
    with pytest.raises(ConfigStoreHTTPError):
        store.write("env/app/default.env", b"A=1\n", "message", expected_sha="stale")


def test_server_errors_report_no_response_body():
    def handler(method, url, payload):
        return 500, {"detail": "SENTINEL-secret"}

    store, _ = client(handler)
    with pytest.raises(ConfigStoreError) as raised:
        store.read("env/app/default.env")
    assert "SENTINEL" not in str(raised.value)
