"""A CLI launch's client for the Factory Backend's Sign-in endpoints. It carries lease tokens and names, never blobs."""

from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urlsplit

import httpx

from sandbox.sign_ins import SelectedAccountUnavailable

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _refuse_unavailable_account(response: httpx.Response) -> None:
    """A 409 that names a selected account stops the launch with that account and its reason. Any other 409 is generic."""
    body = response.json()
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, dict) and detail.get("code") == "sign_in_unavailable":
        raise SelectedAccountUnavailable(detail.get("provider"), detail.get("account_id"),
                                         detail.get("account_name"), detail.get("reason"))


class FactoryBackendTransport:
    def __init__(self, config: Mapping[str, str]) -> None:
        endpoint = (config.get("MODAL_SANDBOX_ENDPOINT_URL") or "").rstrip("/")
        user, password = config.get("WEB_UI_USERNAME"), config.get("WEB_UI_PASSWORD")
        if not endpoint or not user or not password:
            raise RuntimeError("Saved Sign-ins require MODAL_SANDBOX_ENDPOINT_URL and WEB_UI credentials for coordinated allocation")
        url = urlsplit(endpoint)
        if url.scheme != "https" and not (url.scheme == "http" and url.hostname in _LOCAL_HOSTS):
            raise RuntimeError("Sign-in coordination requires an HTTPS Factory Backend endpoint")
        self.endpoint, self.auth = endpoint, (user, password)

    def launch(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/sign-ins/sandbox/launch", body)

    def bind(self, token: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._post(f"/api/sign-ins/sandbox/{token}/bind", body)

    def release(self, token: str, body: dict[str, Any]) -> str:
        return str(self._post(f"/api/sign-ins/sandbox/{token}/release", body).get("result", "unknown"))

    def terminate(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._post("/api/sign-ins/sandbox/terminate", body)

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = httpx.post(f"{self.endpoint}{path}", json=body, auth=self.auth, timeout=60)
            if response.status_code == 409:
                _refuse_unavailable_account(response)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError):
            # The response body and the status text stay out of the message: they can name credentials.
            raise RuntimeError("Sign-in coordination could not be confirmed; refusing an uncoordinated attachment") from None
