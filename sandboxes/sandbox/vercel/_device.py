"""Vercel's official CLI device-authorization flow (RFC 8628), spoken natively from the Factory Host.

The client id is the public identifier the official Vercel CLI uses; the Factory never ships a Vercel App
secret. Endpoints come from Vercel's OpenID discovery document, so a change on Vercel's side is reported as a
failed sign-in instead of being hard-coded wrong.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import httpx

CLI_CLIENT_ID = "cl_HYyOPBNtFMfHhaUn9L4QPfTZz6TP47bp"
DEVICE_SCOPE = "openid offline_access"
DISCOVERY_URL = "https://vercel.com/.well-known/openid-configuration"
USER_AGENT = "software-factory-vercel/1"
# Vercel's discovery answers are static for the process; polling every few seconds should not refetch them.
_ENDPOINTS: dict[str, str] | None = None

Transport = Callable[..., tuple[int, dict[str, Any]]]


class VercelAuthError(RuntimeError):
    """A Vercel authorization step failed; the message is safe to show."""

    def __init__(self, message: str, *, code: str | None = None):
        super().__init__(message)
        self.code = code


def http_transport(timeout: float = 20.0) -> Transport:
    """The production transport: bounded, no redirects, JSON in and out."""

    def send(method: str, url: str, *, form: dict[str, str] | None = None,
             json: dict[str, Any] | None = None, headers: dict[str, str] | None = None
             ) -> tuple[int, dict[str, Any]]:
        merged = {"User-Agent": USER_AGENT, **(headers or {})}
        try:
            with httpx.Client(timeout=timeout, follow_redirects=False) as client:
                response = client.request(method, url, data=form, json=json, headers=merged)
        except httpx.HTTPError as exc:
            raise VercelAuthError(f"Vercel could not be reached ({type(exc).__name__}).") from None
        try:
            body = response.json() if response.content else {}
        except ValueError:
            body = {"message": response.text[:300]}
        return response.status_code, body if isinstance(body, dict) else {"value": body}

    return send


def _error_code(body: dict[str, Any]) -> str | None:
    value = body.get("error")
    return value if isinstance(value, str) else None


class DeviceFlow:
    """Start, poll, refresh, and revoke one Vercel CLI session."""

    def __init__(self, transport: Transport | None = None, *, clock: Callable[[], float] = time.time,
                 discovery_url: str = DISCOVERY_URL):
        self.transport = transport or http_transport()
        self.clock = clock
        self.discovery_url = discovery_url
        self._endpoints: dict[str, str] | None = None

    def endpoints(self) -> dict[str, str]:
        global _ENDPOINTS
        if self._endpoints is None and _ENDPOINTS is not None:
            self._endpoints = _ENDPOINTS
        if self._endpoints is None:
            status, body = self.transport("GET", self.discovery_url)
            if status != 200:
                raise VercelAuthError("Vercel's sign-in endpoints could not be read. Retry the sign-in.")
            names = ("device_authorization_endpoint", "token_endpoint", "revocation_endpoint")
            if body.get("issuer") != "https://vercel.com" or not all(isinstance(body.get(n), str) for n in names):
                raise VercelAuthError("Vercel returned an unexpected sign-in configuration.")
            self._endpoints = {name: str(body[name]) for name in names}
            _ENDPOINTS = self._endpoints
        return self._endpoints

    def start(self) -> dict[str, Any]:
        status, body = self.transport(
            "POST", self.endpoints()["device_authorization_endpoint"],
            form={"client_id": CLI_CLIENT_ID, "scope": DEVICE_SCOPE},
        )
        if status != 200:
            raise VercelAuthError(self._message(body, "Vercel sign-in could not start. Retry."), code=_error_code(body))
        required = ("device_code", "user_code", "verification_uri", "verification_uri_complete", "expires_in", "interval")
        if not all(key in body for key in required):
            raise VercelAuthError("Vercel returned an incomplete sign-in response.")
        return {
            "device_code": str(body["device_code"]),
            "user_code": str(body["user_code"]),
            "verification_uri": str(body["verification_uri"]),
            "verification_uri_complete": str(body["verification_uri_complete"]),
            "interval": max(1, int(body["interval"])),
            "expires_at": self.clock() + int(body["expires_in"]),
        }

    def poll(self, device_code: str) -> tuple[str, dict[str, Any]]:
        """Return ``(state, body)`` where state is ``ready``, ``pending``, ``slow_down``, or ``failed``."""
        status, body = self.transport(
            "POST", self.endpoints()["token_endpoint"],
            form={
                "client_id": CLI_CLIENT_ID,
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": device_code,
            },
        )
        if status == 200:
            if not isinstance(body.get("access_token"), str) or not body["access_token"]:
                raise VercelAuthError("Vercel returned an incomplete sign-in token.")
            return "ready", body
        code = _error_code(body)
        if code == "authorization_pending":
            return "pending", body
        if code == "slow_down":
            return "slow_down", body
        if code in ("access_denied", "expired_token"):
            return "failed", body
        raise VercelAuthError(self._message(body, "Vercel sign-in could not complete. Retry."), code=code)

    def refresh(self, refresh_token: str) -> tuple[int, dict[str, Any]]:
        return self.transport(
            "POST", self.endpoints()["token_endpoint"],
            form={"client_id": CLI_CLIENT_ID, "grant_type": "refresh_token", "refresh_token": refresh_token},
        )

    def revoke(self, token: str) -> None:
        try:
            self.transport(
                "POST", self.endpoints()["revocation_endpoint"],
                form={"client_id": CLI_CLIENT_ID, "token": token},
            )
        except Exception:  # noqa: BLE001 - disconnecting locally must not depend on Vercel being reachable
            pass

    @staticmethod
    def _message(body: dict[str, Any], fallback: str) -> str:
        description = body.get("error_description")
        return str(description)[:300] if isinstance(description, str) and description else fallback
