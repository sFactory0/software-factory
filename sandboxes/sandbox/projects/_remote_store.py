"""The Factory Backend Project Record API client, used by the CLI from a Development Sandbox.

The host owns the records in `factory.db`. This client keeps the same read/write/list contract as the
Project Store, so the existing manifest, comparison, decision, and environment stores work unchanged.
"""

from __future__ import annotations

import base64
import os
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from sandbox.config import (
    is_file_accessible,
    parse_env_file,
    resolve_dotenv_candidates,
    resolve_factory_endpoint,
)
from sandbox.config_store import (
    ConfigStoreError,
    ConfigStoreHTTPError,
    StoredCommit,
    StoredFile,
)

Request = Callable[[str, str, dict[str, Any] | None], tuple[int, Any]]
_TIMEOUT_SECONDS = 20.0
PROJECT_RECORD_API = "/api/project-records"


class RemoteProjectRecordStore:
    """A thin, allowlisted client for a Factory record API on a Factory Host or Local Factory.

    `api` names the route family: the Project Store (`/api/project-records`, the default) or the Factory
    Config Store (`/api/config-records`, ADR 0211). Both keep the same read/write/delete contract.
    """

    def __init__(
        self,
        endpoint: str,
        username: str = "",
        password: str = "",
        *,
        token: str | None = None,
        request: Request | None = None,
        api: str = PROJECT_RECORD_API,
    ):
        self.endpoint = endpoint.rstrip("/")
        self.username, self.password = username, password
        self.token = token
        self.api = api
        self._request = request or self._http_request

    def _http_request(
        self, method: str, url: str, payload: dict[str, Any] | None
    ) -> tuple[int, Any]:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else None
        try:
            with httpx.Client(
                auth=(self.username, self.password) if not self.token else None,
                headers=headers,
                timeout=_TIMEOUT_SECONDS,
                follow_redirects=False,
            ) as client:
                response = client.request(method, url, json=payload)
        except httpx.HTTPError as exc:
            raise ConfigStoreError(
                f"Factory record API request failed: {type(exc).__name__}"
            ) from None
        try:
            body = response.json() if response.content else {}
        except ValueError:
            body = {"message": response.text[:500]}
        return response.status_code, body

    def _call(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        accepted=(200,),
    ) -> Any:
        status, body = self._request(method, f"{self.endpoint}{path}", payload)
        if status not in accepted:
            if status in (404, 409):
                raise ConfigStoreHTTPError(status, body, path)
            message = body.get("detail") if isinstance(body, dict) else None
            raise ConfigStoreError(
                f"Factory record API request failed ({status}): {message or 'no detail'}"
            )
        return body

    @staticmethod
    def _record_path(path: str) -> str:
        return urllib.parse.quote(path, safe="/")

    def read(self, path: str) -> StoredFile | None:
        try:
            body = self._call("GET", f"{self.api}/{self._record_path(path)}")
        except ConfigStoreHTTPError as exc:
            if exc.status == 404:
                return None
            raise
        try:
            content = base64.b64decode(
                str(body["content"]).encode("ascii"), validate=True
            )
        except (KeyError, ValueError) as exc:
            raise ConfigStoreError(
                "Factory Project API returned malformed record content"
            ) from exc
        return StoredFile(
            str(body.get("path") or path), content, str(body.get("sha") or "")
        )

    def write(
        self,
        path: str,
        content: bytes,
        message: str,
        *,
        expected_sha: str | None = None,
    ) -> StoredCommit:
        del message
        body = self._call(
            "PUT",
            f"{self.api}/{self._record_path(path)}",
            {
                "content": base64.b64encode(content).decode("ascii"),
                "expected_sha": expected_sha,
            },
            accepted=(200, 201),
        )
        return StoredCommit(
            str(body.get("path") or path),
            str(body.get("sha") or ""),
            str(body.get("sha") or ""),
            size=int(body.get("size") or len(content)),
        )

    def upsert(self, path: str, content: bytes, message: str) -> StoredCommit:
        current = self.read(path)
        return self.write(
            path, content, message, expected_sha=current.sha if current else None
        )

    def delete(self, path: str, expected_sha: str, message: str) -> None:
        del message
        self._call(
            "DELETE",
            f"{self.api}/{self._record_path(path)}",
            {"expected_sha": expected_sha},
            accepted=(200, 204),
        )

    def list_directory(self, path: str) -> list[dict]:
        body = self._call(
            "GET",
            f"{self.api}?directory={urllib.parse.quote(path, safe='')}",
        )
        return list(body.get("entries") or []) if isinstance(body, dict) else []

    def list_tree(self) -> list[dict]:
        body = self._call("GET", f"{self.api}/tree")
        return list(body.get("entries") or []) if isinstance(body, dict) else []

    def read_bundle(self, repository: str) -> dict[str, Any] | None:
        """This credential's repository bundle, decoded to the shape of a local bundle (ADR 0208).

        The Factory Host answers only for the credential's own repository and refuses any other name with 403.
        """
        query = urllib.parse.urlencode({"repository": repository})
        try:
            body = self._call("GET", f"{self.api}/bundle?{query}")
        except ConfigStoreHTTPError as exc:
            if exc.status == 404:
                return None
            raise
        try:
            return {
                "env_map_content": body.get("env_map_content"),
                "mappings": [(str(source), str(dest)) for source, dest in body.get("mappings") or []],
                "files": {
                    str(name): base64.b64decode(str(encoded).encode("ascii"), validate=True).decode("utf-8")
                    for name, encoded in (body.get("files") or {}).items()
                },
                "git_identity": dict(body.get("git_identity") or {}),
            }
        except (AttributeError, TypeError, ValueError) as exc:
            raise ConfigStoreError("Factory Project API returned a malformed bundle") from exc

    def api(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        accepted=(200, 201),
    ) -> Any:
        """Call a higher-level Project API action (provision, import) on the same Factory."""
        return self._call(method, path, payload, accepted=accepted)


def _environment() -> dict[str, str]:
    values = dict(os.environ)
    for candidate in resolve_dotenv_candidates():
        if is_file_accessible(Path(candidate)):
            for key, value in parse_env_file(candidate).items():
                values.setdefault(key, value)
            break
    return values


def open_project_record_store() -> Any:
    """The host store when running a Local Factory, otherwise the remote Project Record API."""
    if os.environ.get("FACTORY_BACKEND_LOCAL") == "1":
        from sandbox.projects._record_store import default_project_record_store

        return default_project_record_store()
    values = _environment()
    token = (values.get("FACTORY_API_TOKEN") or "").strip()
    endpoint = (values.get("FACTORY_API_URL") or "").strip() or resolve_factory_endpoint(values)
    if endpoint and token:
        return RemoteProjectRecordStore(endpoint, token=token)
    username = values.get("WEB_UI_USERNAME", "")
    password = values.get("WEB_UI_PASSWORD", "")
    if not endpoint or not username or not password:
        raise ConfigStoreError(
            "Factory Project records live on the Factory Host. A Development Sandbox needs its launch-time "
            "FACTORY_API_TOKEN; the operator can also set MODAL_SANDBOX_ENDPOINT_URL and WEB_UI_USERNAME/"
            "WEB_UI_PASSWORD, or use the Factory Dashboard."
        )
    return RemoteProjectRecordStore(endpoint, username, password)


__all__ = ["RemoteProjectRecordStore", "open_project_record_store"]
