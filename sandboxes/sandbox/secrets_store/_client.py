"""HTTP client for the Secrets Store API on the Factory Host (ADR 0241).

The Factory Backend holds the Store's bearer token and never a private key. It is enabled only when
SECRETS_STORE_ENABLED is set, which is the cutover: until then the repository environment record store stays the source.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from dataclasses import dataclass
import os
from typing import Any
from urllib.parse import quote

import httpx

DEFAULT_URL = "http://172.24.0.1:8790"
TIMEOUT_SECONDS = 15.0
_TRUE = {"1", "true", "yes", "on"}


class SecretsStoreError(RuntimeError):
    """The Secrets Store refused or could not be reached. ``current_revision`` is set for a stale write."""

    def __init__(self, message: str, status: int | None = None, current_revision: int | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.current_revision = current_revision


def enabled(environ: Mapping[str, str] | None = None) -> bool:
    env = os.environ if environ is None else environ
    return (env.get("SECRETS_STORE_ENABLED") or "").strip().lower() in _TRUE


def writes_enabled(environ: Mapping[str, str] | None = None) -> bool:
    """A sandbox's flag: its CLI sends env files as plain text to the Factory Backend (ADR 0241)."""
    env = os.environ if environ is None else environ
    return (env.get("SECRETS_STORE_WRITES") or "").strip().lower() in _TRUE


@dataclass(frozen=True)
class StoreSettings:
    url: str
    token: str | None


def settings_from_env(environ: Mapping[str, str] | None = None) -> StoreSettings:
    env = os.environ if environ is None else environ
    return StoreSettings(
        url=(env.get("SECRETS_STORE_URL") or DEFAULT_URL).rstrip("/"),
        token=env.get("SECRETS_STORE_TOKEN") or None,
    )


class SecretsStoreClient:
    def __init__(self, settings: StoreSettings, transport: httpx.BaseTransport | None = None) -> None:
        headers = {"Accept": "application/json"}
        if settings.token:
            headers["Authorization"] = f"Bearer {settings.token}"
        self._client = httpx.Client(base_url=settings.url, headers=headers, timeout=TIMEOUT_SECONDS, transport=transport)

    def close(self) -> None:
        self._client.close()

    @staticmethod
    def _path(repository: str) -> str:
        owner, _, repo = repository.partition("/")
        if not owner or not repo:
            raise SecretsStoreError("A repository is named by its owner and repository name.")
        return f"/internal/repositories/{quote(owner, safe='')}/{quote(repo, safe='')}"

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise SecretsStoreError(f"The Secrets Store is not reachable ({type(exc).__name__}).") from None
        return response

    def bundle(self, repository: str) -> dict[str, Any]:
        response = self._send("GET", f"{self._path(repository)}/bundle")
        if response.status_code == 401:
            raise SecretsStoreError("The Secrets Store refused the Factory Backend's token.", 401)
        if response.status_code != 200:
            raise SecretsStoreError(f"The Secrets Store answered {response.status_code} for the bundle.", response.status_code)
        return response.json()

    def records(self, repository: str) -> list[dict[str, Any]]:
        response = self._send("GET", f"{self._path(repository)}/records")
        if response.status_code != 200:
            raise SecretsStoreError(f"The Secrets Store answered {response.status_code} for the records.", response.status_code)
        return list(response.json().get("records", []))

    def recipient(self) -> str | None:
        response = self._send("GET", "/health")
        if response.status_code != 200:
            raise SecretsStoreError(f"The Secrets Store answered {response.status_code} for health.", response.status_code)
        return response.json().get("recipient")

    def intake(
        self,
        repository: str,
        kind: str,
        name: str,
        ciphertext: bytes,
        *,
        expected_revision: int | None,
        actor: str,
    ) -> int:
        body = {
            "ciphertext_b64": base64.b64encode(ciphertext).decode("ascii"),
            "expected_revision": expected_revision,
            "actor": actor,
        }
        response = self._send("PUT", f"{self._path(repository)}/records/{quote(kind, safe='')}/{quote(name, safe='')}", json=body)
        if response.status_code == 200:
            return int(response.json()["revision"])
        detail = response.json().get("detail", "") if response.headers.get("content-type", "").startswith("application/json") else ""
        if response.status_code == 409:
            raise SecretsStoreError(str(detail), 409, response.json().get("current_revision"))
        raise SecretsStoreError(str(detail) or f"The Secrets Store answered {response.status_code}.", response.status_code)


def open_client(environ: Mapping[str, str] | None = None) -> SecretsStoreClient:
    return SecretsStoreClient(settings_from_env(environ))


def store_recipient() -> str | None:
    """The Store's public recipient, which sandboxes' CLIs encrypt to (ADR 0241). None while no key is active."""
    client = open_client()
    try:
        return client.recipient()
    except SecretsStoreError:
        return None
    finally:
        client.close()
