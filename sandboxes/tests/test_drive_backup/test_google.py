"""Google OAuth and Drive v3 request-shape tests with a scripted HTTP transport."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sandbox.drive_backup._google import (
    APP_KIND,
    SCOPE,
    TOKEN_URL,
    UPLOAD_API,
    DriveRejected,
    GoogleDriveClient,
    archive_name,
    is_archive_name,
)

pytestmark = pytest.mark.slow_sandbox


def test_authorize_url_requests_only_drive_file_and_offline_consent():
    client = GoogleDriveClient(
        "client-id",
        "client-secret",
        http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
    )
    url = client.authorize_url(
        "https://factory.example/api/drive-backup/callback", "state-1", "verifier-1"
    )
    query = parse_qs(urlsplit(url).query)
    assert query["scope"] == [SCOPE]
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["state"] == ["state-1"]
    assert query["redirect_uri"] == [
        "https://factory.example/api/drive-backup/callback"
    ]
    assert query["code_challenge_method"] == ["S256"]
    assert query["code_challenge"]


def test_exchange_refresh_and_folder_upload_list_download_delete():
    now = datetime(2026, 12, 8, 1, 2, 3, tzinfo=UTC)
    name = archive_name(now)
    assert name == "software-factory-usage-2026-12-08T010203Z.tar.gz.age"
    assert is_archive_name(name)
    assert not is_archive_name("software-factory-usage-latest.tar.gz.age")

    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url == TOKEN_URL:
            return httpx.Response(
                200,
                json={
                    "access_token": "access-1",
                    "refresh_token": "refresh-1",
                    "expires_in": 3600,
                    "scope": SCOPE,
                },
            )
        if request.url.path == "/drive/v3/about":
            return httpx.Response(
                200,
                json={
                    "user": {
                        "emailAddress": "op@example.com",
                        "displayName": "Operator",
                    }
                },
            )
        if request.url.path == "/drive/v3/files" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "files": [
                        {"id": "folder-1", "name": "Software Factory Backups"},
                        {
                            "id": "file-1",
                            "name": name,
                            "size": "13",
                            "createdTime": "2026-12-08T01:02:03Z",
                            "md5Checksum": hashlib.md5(b"archive-bytes").hexdigest(),
                        },
                    ]
                },
            )
        if request.url.path == "/drive/v3/files" and request.method == "POST":
            return httpx.Response(
                201, json={"id": "folder-new", "name": "Software Factory Backups"}
            )
        if request.url.path == urlsplit(UPLOAD_API).path + "/files":
            return httpx.Response(
                200, headers={"Location": "https://upload.example/session-1"}
            )
        if request.url.host == "upload.example":
            body = request.content
            return httpx.Response(
                200,
                json={
                    "id": "file-1",
                    "name": name,
                    "size": str(len(body)),
                    "createdTime": "2026-12-08T01:02:03Z",
                    "md5Checksum": hashlib.md5(body).hexdigest(),
                },
            )
        if (
            request.url.path == "/drive/v3/files/file-1"
            and request.url.params.get("alt") == "media"
        ):
            return httpx.Response(200, content=b"archive-bytes")
        if request.url.path == "/drive/v3/files/file-1":
            return httpx.Response(
                200,
                json={
                    "id": "file-1",
                    "name": name,
                    "parents": ["folder-1"],
                    "size": "13",
                    "md5Checksum": hashlib.md5(b"archive-bytes").hexdigest(),
                },
            )
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404, json={"error": "unexpected"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = GoogleDriveClient("client-id", "client-secret", http=http)
    payload = client.exchange_code(
        "code-1", "https://factory.example/api/drive-backup/callback", "verifier-1"
    )
    assert payload["refresh_token"] == "refresh-1"
    assert client.get_account()["email"] == "op@example.com"
    assert client.ensure_folder()["id"] == "folder-1"
    uploaded = client.upload_archive("folder-1", name, b"archive-bytes")
    assert uploaded["id"] == "file-1"
    assert [item["id"] for item in client.list_archives("folder-1")] == ["file-1"]
    item, data = client.download_archive("folder-1", "file-1")
    assert item["parents"] == ["folder-1"] and data == b"archive-bytes"
    client.delete_archive("folder-1", "file-1")

    upload_request = next(
        r for r in requests if r.url.path == urlsplit(UPLOAD_API).path + "/files"
    )
    metadata = json.loads(upload_request.content)
    assert metadata["parents"] == ["folder-1"]
    assert metadata["appProperties"]["kind"] == APP_KIND


def test_download_and_delete_refuse_a_file_outside_the_backup_folder():
    name = archive_name(datetime(2026, 12, 8, tzinfo=UTC))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url == TOKEN_URL:
            return httpx.Response(200, json={"access_token": "a", "expires_in": 3600})
        return httpx.Response(
            200,
            json={
                "id": "file-x",
                "name": name,
                "parents": ["elsewhere"],
                "md5Checksum": "00",
            },
        )

    client = GoogleDriveClient(
        "id", "secret", http=httpx.Client(transport=httpx.MockTransport(handler))
    )
    client.set_refresh_token("refresh")
    with pytest.raises(DriveRejected):
        client.download_archive("folder-1", "file-x")
    with pytest.raises(DriveRejected):
        client.delete_archive("folder-1", "file-x")
