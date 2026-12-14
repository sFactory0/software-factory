"""Minimal Docker Cloud Sandboxes REST client (the SDK is TypeScript-only).

Management requests use the Docker access token; sandbox requests use a short-lived
credential scoped to one sandbox (ADR 0210). No method logs a token or a command's
environment.
"""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from ._errors import DockerAuthError, DockerError, DockerNotFound, DockerUnavailable

CLOUD_BASE_URL = "https://connect.docker.com/sandboxes"
API_PREFIX = "/v1"
# Docker pulls a large image before it answers a create request; a short timeout loses
# the accepted sandbox. Readiness and pairing still poll with short calls.
REQUEST_TIMEOUT_SECONDS = 600
DEFAULT_WAIT_SECONDS = 900
DEFAULT_POLL_SECONDS = 2.0
_ENDPOINT_TTL_SECONDS = 300
_ENDPOINT_REFRESH_SKEW_SECONDS = 30
_TOKEN_REFRESH_SKEW_SECONDS = 30


@dataclass(frozen=True)
class Response:
    """One HTTP response, so tests can inject a transport without a network."""

    status: int
    headers: Mapping[str, str]
    body: bytes


@dataclass(frozen=True)
class DockerExecResult:
    """The captured result of one command run to completion inside a sandbox."""

    exit_code: int
    stdout: str
    stderr: str
    incomplete: bool = False

    @property
    def output(self) -> str:
        return (self.stdout + self.stderr).strip()

    def require_success(self, action: str) -> "DockerExecResult":
        if self.exit_code != 0:
            detail = self.output[-1200:] or f"exit code {self.exit_code}"
            raise DockerError(f"{action} failed: {detail}")
        return self


Transport = Callable[[str, str, Mapping[str, str], bytes | None], Response]


def urllib_transport(method: str, url: str, headers: Mapping[str, str], body: bytes | None) -> Response:
    """Send one request with the standard library; an HTTP error is still a response."""
    request = urllib.request.Request(url, data=body, method=method, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return Response(response.status, dict(response.headers), response.read())
    except urllib.error.HTTPError as exc:
        return Response(exc.code, dict(exc.headers or {}), exc.read())
    except urllib.error.URLError as exc:
        raise DockerUnavailable(f"Docker Cloud could not be reached: {exc.reason}") from None
    except TimeoutError:
        raise DockerUnavailable("Docker Cloud did not answer in time.") from None


def _decode(value: Any) -> str:
    """A ``format: byte`` field is base64; tolerate a server that already sent text."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    text = str(value)
    try:
        return base64.b64decode(text, validate=True).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - not every server encodes every field
        return text


def _error_message(payload: Any, fallback: str) -> tuple[str, str | None]:
    if isinstance(payload, Mapping):
        message = str(payload.get("message") or payload.get("error") or "").strip()
        code = str(payload.get("code") or "").strip() or None
        if message:
            return message, code
    return fallback, None


class DockerClient:
    """One Docker account's management client, shared by launch, status and termination."""

    def __init__(
        self,
        token: str | Callable[[], str],
        *,
        base_url: str = CLOUD_BASE_URL,
        transport: Transport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._token_source = token if callable(token) else (lambda: token)
        self.base_url = base_url.rstrip("/")
        self._transport = transport or urllib_transport
        self._clock = clock
        self._endpoints: dict[str, tuple[str, str, float]] = {}

    # -- request plumbing -------------------------------------------------

    def _token(self) -> str:
        token = str(self._token_source() or "").strip()
        if not token:
            raise DockerAuthError(
                "The Docker Connection is missing. Sign in with Docker in Factory Settings > Connections."
            )
        return token

    def _request(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, Any] | None = None,
        body: Any = None,
        headers: Mapping[str, str] | None = None,
        base_url: str | None = None,
        raw_body: bytes | None = None,
        content_type: str = "application/json",
        token: str | None = None,
    ) -> Response:
        url = (base_url or self.base_url) + path
        if query:
            clean = {key: value for key, value in query.items() if value is not None}
            if clean:
                url = f"{url}?{urllib.parse.urlencode(clean)}"
        request_headers = {
            "Authorization": f"Bearer {token or self._token()}",
            "Accept": "application/json",
        }
        payload = raw_body
        if raw_body is None and body is not None:
            payload = json.dumps(body, separators=(",", ":")).encode("utf-8")
        if payload is not None:
            request_headers["Content-Type"] = content_type
        if headers:
            request_headers.update(headers)
        response = self._transport(method, url, request_headers, payload)
        if response.status >= 400:
            self._raise(response, method, path)
        return response

    def _raise(self, response: Response, method: str, path: str) -> None:
        try:
            payload = json.loads(response.body.decode("utf-8")) if response.body else None
        except Exception:  # noqa: BLE001 - a non-JSON error still needs a safe message
            payload = None
        message, code = _error_message(payload, f"Docker Cloud returned HTTP {response.status}.")
        if response.status in (401, 403):
            raise DockerAuthError(
                "Docker refused the request. Reconnect Docker in Factory Settings > Connections, "
                "and confirm the account has Cloud Sandboxes access."
            )
        if response.status == 404:
            raise DockerNotFound(message, status=response.status, code=code)
        if response.status in (408, 425, 429) or response.status >= 500:
            raise DockerUnavailable(message, status=response.status, code=code)
        raise DockerError(message, status=response.status, code=code)

    def _json(self, response: Response) -> Any:
        try:
            return json.loads(response.body.decode("utf-8")) if response.body else {}
        except ValueError:
            raise DockerUnavailable("Docker Cloud returned an unreadable response.") from None

    @staticmethod
    def _uid(name: str) -> str:
        """The path segment for a resource named ``sandboxes/<uid>``."""
        clean = str(name or "").strip().strip("/")
        return clean.split("/", 1)[1] if clean.startswith("sandboxes/") else clean

    # -- sandbox lifecycle ------------------------------------------------

    def create_sandbox(
        self,
        *,
        display_name: str,
        image_ref: str,
        cpus: int = 2,
        memory_mib: int = 4096,
        timeout_seconds: int = 86400,
        labels: Mapping[str, str] | None = None,
        idempotency_key: str | None = None,
        platform: str = "amd64",
    ) -> dict[str, Any]:
        """Admit one sandbox that deletes itself at its deadline (ADR 0210)."""
        body = {
            "displayName": display_name,
            "imageRef": image_ref,
            "platform": {"os": "linux", "architecture": platform},
            "resources": {"cpus": cpus, "memoryMib": memory_mib},
            "features": {
                "timeouts": {
                    "timeout": f"{int(timeout_seconds)}s",
                    "onTimeout": "delete",
                    "autoResume": False,
                }
            },
            "startupExecution": {"rawImage": {"start": {"argv": ["/bin/sh", "-lc", "exec sleep infinity"]}}},
            "labels": dict(labels or {}),
        }
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        return self._json(self._request("POST", f"{API_PREFIX}/sandboxes", body=body, headers=headers))

    def get_sandbox(self, sandbox: str) -> dict[str, Any]:
        uid = self._uid(sandbox)
        return self._json(self._request("GET", f"{API_PREFIX}/sandboxes/{urllib.parse.quote(uid)}"))

    def list_sandboxes(self, *, filter: str | None = None, page_size: int = 100) -> list[dict[str, Any]]:
        """Every sandbox in the account, following ``nextPageToken``."""
        items: list[dict[str, Any]] = []
        token: str | None = None
        while True:
            payload = self._json(
                self._request(
                    "GET",
                    f"{API_PREFIX}/sandboxes",
                    query={"pageSize": page_size, "pageToken": token, "filter": filter},
                )
            )
            items.extend(payload.get("sandboxes") or [])
            token = payload.get("nextPageToken") or None
            if not token:
                return items

    def wait_running(
        self,
        sandbox: str,
        *,
        timeout: int = DEFAULT_WAIT_SECONDS,
        poll_interval: float = DEFAULT_POLL_SECONDS,
        on_status: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Read the sandbox until it is running; a failure or a deadline stops the wait."""
        deadline = self._clock() + timeout
        seen: set[str] = set()
        while True:
            resource = self.get_sandbox(sandbox)
            core = resource.get("core") or {}
            status = str(core.get("status") or "unknown")
            if on_status and status not in seen:
                seen.add(status)
                on_status(f"factory: Docker sandbox status is {status}")
            if status == "running":
                return resource
            if status == "failed":
                failure = resource.get("failure") or {}
                message, _ = _error_message(failure, "Docker Cloud could not start the sandbox.")
                raise DockerError(message)
            if self._clock() >= deadline:
                raise DockerUnavailable(f"Docker sandbox did not become ready within {timeout} seconds.")
            time.sleep(poll_interval)

    def delete_sandbox(self, sandbox: str, *, wait_seconds: int = 180) -> bool:
        """Delete one sandbox and wait until Docker reports it gone; a missing sandbox is success."""
        uid = self._uid(sandbox)
        try:
            resource = self.get_sandbox(uid)
        except DockerNotFound:
            return True
        etag = str((resource.get("core") or {}).get("etag") or "")
        headers = {"If-Match": etag} if etag else {}
        try:
            response = self._request(
                "DELETE",
                f"{API_PREFIX}/sandboxes/{urllib.parse.quote(uid)}",
                query={"force": "true"},
                headers=headers,
            )
        except DockerNotFound:
            # The sandbox disappeared after its etag was read; the desired end state is already true.
            return True
        if response.status == 204:
            return True
        deadline = self._clock() + wait_seconds
        while self._clock() < deadline:
            try:
                current = self.get_sandbox(uid)
            except DockerNotFound:
                return True
            if str((current.get("core") or {}).get("status") or "") == "failed":
                raise DockerError("Docker Cloud could not delete the sandbox.")
            time.sleep(DEFAULT_POLL_SECONDS)
        raise DockerUnavailable("Docker Cloud did not confirm the sandbox deletion.")

    def create_port(self, sandbox: str, number: int, *, protocol: str = "tcp") -> dict[str, Any]:
        """Publish one sandbox port; a repeat returns the existing publication."""
        uid = self._uid(sandbox)
        try:
            return self._json(
                self._request(
                    "POST",
                    f"{API_PREFIX}/sandboxes/{urllib.parse.quote(uid)}/ports",
                    body={"port": {"number": int(number), "protocol": protocol}},
                )
            )
        except DockerError as exc:
            if exc.status != 409:
                raise
        payload = self._json(
            self._request("GET", f"{API_PREFIX}/sandboxes/{urllib.parse.quote(uid)}/ports")
        )
        for port in payload.get("ports") or []:
            if int(port.get("number") or 0) == int(number):
                return port
        raise DockerError(f"Docker Cloud did not publish port {number}.")

    # -- sandbox endpoint -------------------------------------------------

    def _endpoint(self, sandbox: str) -> tuple[str, str]:
        """The endpoint URI and a fresh scoped credential for one sandbox."""
        uid = self._uid(sandbox)
        cached = self._endpoints.get(uid)
        now = self._clock()
        if cached and cached[2] - _ENDPOINT_REFRESH_SKEW_SECONDS > now:
            return cached[0], cached[1]
        resource = self.get_sandbox(uid)
        endpoint = (resource.get("core") or {}).get("endpoint") or {}
        uri = str(endpoint.get("uri") or "").rstrip("/")
        if not uri:
            raise DockerUnavailable("Docker Cloud did not report the sandbox endpoint.")
        credential = self._json(
            self._request(
                "POST",
                f"{API_PREFIX}/sandboxes/{urllib.parse.quote(uid)}/endpoint-credentials",
                body={
                    "permissions": ["sandboxesExec", "sandboxesFilesRead", "sandboxesFilesWrite"],
                    "ttl": f"{_ENDPOINT_TTL_SECONDS}s",
                },
            )
        )
        token = str(credential.get("token") or "")
        if not token:
            raise DockerAuthError("Docker Cloud did not issue a sandbox credential.")
        self._endpoints[uid] = (uri, token, now + _ENDPOINT_TTL_SECONDS)
        return uri, token

    def exec(
        self,
        sandbox: str,
        cmd: list[str],
        *,
        env: Mapping[str, str] | None = None,
        working_dir: str | None = None,
        user: str | None = None,
    ) -> DockerExecResult:
        """Run one command to completion inside the sandbox."""
        if not cmd:
            raise ValueError("Docker exec needs at least one command argument.")
        uri, token = self._endpoint(sandbox)
        body: dict[str, Any] = {"cmd": list(cmd)}
        if env:
            body["env"] = {str(key): str(value) for key, value in env.items()}
        if working_dir:
            body["workingDir"] = working_dir
        if user:
            body["user"] = user
        payload = self._json(
            self._request(
                "POST",
                f"{API_PREFIX}/processes/exec",
                body=body,
                base_url=uri,
                token=token,
            )
        )
        return DockerExecResult(
            exit_code=int(payload.get("exitCode") or 0),
            stdout=_decode(payload.get("stdout")),
            stderr=_decode(payload.get("stderr")),
            incomplete=bool(payload.get("incomplete")),
        )

    def mkdir(self, sandbox: str, path: str, *, parents: bool = True, mode: int | None = None) -> None:
        uri, token = self._endpoint(sandbox)
        body: dict[str, Any] = {"path": path, "parents": parents}
        if mode is not None:
            body["mode"] = mode
        self._request("PUT", f"{API_PREFIX}/files/directories", body=body, base_url=uri, token=token)

    def write_file(self, sandbox: str, path: str, content: bytes, *, mode: int = 0o600) -> None:
        """Write one file with explicit Unix permission bits."""
        uri, token = self._endpoint(sandbox)
        self._request(
            "PUT",
            f"{API_PREFIX}/files/content",
            query={"path": path, "mode": mode},
            raw_body=content,
            content_type="application/octet-stream",
            base_url=uri,
            token=token,
        )

    def read_file(self, sandbox: str, path: str) -> bytes:
        uri, token = self._endpoint(sandbox)
        response = self._request(
            "GET",
            f"{API_PREFIX}/files/content",
            query={"path": path},
            base_url=uri,
            token=token,
        )
        return response.body
