"""The Docker Cloud REST client through a scripted transport: lifecycle, exec, files, deletion, and failures."""

import base64
import json
import urllib.parse

import pytest

from sandbox.docker._client import CLOUD_BASE_URL, DockerClient, Response
from sandbox.docker._errors import DockerAuthError, DockerNotFound, DockerUnavailable

pytestmark = pytest.mark.slow_sandbox

TOKEN = "management-secret"
ENDPOINT_URI = "https://abc.sandbox.docker.com/"


class FakeTransport:
    """A scripted transport: each request consumes one queued response and is recorded."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict[str, str], bytes | None]] = []
        self.replies: list[Response] = []

    def __call__(self, method: str, url: str, headers, body) -> Response:
        self.requests.append((method, url, dict(headers), body))
        if not self.replies:
            raise AssertionError(f"unexpected request {method} {url}")
        return self.replies.pop(0)


def reply(status: int = 200, payload=None) -> Response:
    body = b"" if payload is None else json.dumps(payload).encode("utf-8")
    return Response(status, {}, body)


def sandbox_resource(*, uri: str = ENDPOINT_URI, etag: str = "etag-1") -> Response:
    return reply(payload={"core": {"status": "running", "etag": etag, "endpoint": {"uri": uri}}})


def endpoint_credential() -> Response:
    return reply(payload={"token": "endpoint-secret"})


def encoded(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


@pytest.fixture
def transport() -> FakeTransport:
    return FakeTransport()


@pytest.fixture
def client(transport) -> DockerClient:
    return DockerClient(TOKEN, transport=transport)


def test_create_sandbox_asks_for_a_24_hour_sandbox_that_deletes_itself(client, transport):
    transport.replies.append(reply(payload={"name": "sandboxes/abc"}))

    created = client.create_sandbox(
        display_name="factory-demo",
        image_ref="docker.io/library/ubuntu:24.04",
        cpus=4,
        memory_mib=8192,
        idempotency_key="launch-1",
    )

    assert created == {"name": "sandboxes/abc"}
    method, url, headers, body = transport.requests[-1]
    sent = json.loads(body)
    assert (method, url) == ("POST", f"{CLOUD_BASE_URL}/v1/sandboxes")
    assert headers["Idempotency-Key"] == "launch-1"
    assert sent["imageRef"] == "docker.io/library/ubuntu:24.04"
    assert sent["resources"] == {"cpus": 4, "memoryMib": 8192}
    assert sent["features"]["timeouts"] == {"timeout": "86400s", "onTimeout": "delete", "autoResume": False}


def test_exec_gets_a_scoped_credential_and_runs_the_command_at_the_endpoint(client, transport):
    transport.replies.extend(
        [
            sandbox_resource(),
            endpoint_credential(),
            reply(payload={"exitCode": 0, "stdout": encoded("hello\n"), "stderr": encoded("")}),
        ]
    )

    result = client.exec(
        "sandboxes/abc", ["bash", "-lc", "echo hello"], env={"GREETING": "hello"}, working_dir="/root"
    )

    assert (result.exit_code, result.stdout, result.stderr) == (0, "hello\n", "")
    credential = transport.requests[1]
    assert credential[0] == "POST" and credential[1].endswith("/v1/sandboxes/abc/endpoint-credentials")
    assert set(json.loads(credential[3])["permissions"]) == {
        "sandboxesExec",
        "sandboxesFilesRead",
        "sandboxesFilesWrite",
    }
    command = transport.requests[2]
    assert command[1] == "https://abc.sandbox.docker.com/v1/processes/exec"
    assert command[2]["Authorization"] == "Bearer endpoint-secret"
    assert json.loads(command[3]) == {
        "cmd": ["bash", "-lc", "echo hello"],
        "env": {"GREETING": "hello"},
        "workingDir": "/root",
    }


def test_write_file_sends_the_bytes_and_permission_bits_to_the_endpoint(client, transport):
    transport.replies.extend([sandbox_resource(), endpoint_credential(), reply()])

    client.write_file("sandboxes/abc", "/root/.config/example key", b"content", mode=0o644)

    method, url, headers, body = transport.requests[-1]
    parts = urllib.parse.urlsplit(url)
    assert method == "PUT" and parts.path == "/v1/files/content"
    assert urllib.parse.parse_qs(parts.query) == {
        "path": ["/root/.config/example key"],
        "mode": ["420"],
    }
    assert headers["Content-Type"] == "application/octet-stream"
    assert body == b"content"


def test_delete_sandbox_uses_the_etag_and_a_missing_sandbox_is_success(client, transport):
    transport.replies.extend([sandbox_resource(etag="etag-1"), reply(204)])

    assert client.delete_sandbox("sandboxes/abc") is True

    method, url, headers, _ = transport.requests[-1]
    assert (method, url) == ("DELETE", f"{CLOUD_BASE_URL}/v1/sandboxes/abc?force=true")
    assert headers["If-Match"] == "etag-1"

    transport.replies.append(reply(404))
    assert client.delete_sandbox("sandboxes/gone") is True


def test_a_sandbox_that_disappears_between_read_and_delete_is_already_gone(client, transport):
    transport.replies.extend([sandbox_resource(), reply(404)])

    assert client.delete_sandbox("sandboxes/abc") is True


@pytest.mark.parametrize(
    "status, expected",
    [(401, DockerAuthError), (403, DockerAuthError), (404, DockerNotFound), (500, DockerUnavailable)],
)
def test_management_failures_raise_the_matching_docker_error(client, transport, status, expected):
    transport.replies.append(reply(status, payload={"message": "refused"}))

    with pytest.raises(expected) as caught:
        client.get_sandbox("sandboxes/abc")

    assert TOKEN not in str(caught.value)


def test_a_missing_connection_is_an_auth_error_before_any_request(transport):
    client = DockerClient("", transport=transport)

    with pytest.raises(DockerAuthError, match="missing"):
        client.get_sandbox("sandboxes/abc")

    assert transport.requests == []
