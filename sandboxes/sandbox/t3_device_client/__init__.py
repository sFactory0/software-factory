"""T3 Connect transport for remotely managed device sign-ins."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from importlib.resources import files
from typing import Any


@dataclass
class RemoteError(Exception):
    """Safe, classified failure from a remote T3 environment."""

    code: str
    message: str
    approval_code: str | None = None

    def __str__(self) -> str:
        return self.message


class DeviceClient:
    """Small Python facade over the packaged Node T3 wire-protocol client."""

    def __init__(self, *, node: str = "node", timeout: float = 45) -> None:
        self._node = node
        self._timeout = timeout
        self._script = str(files(__package__).joinpath("transport.mjs"))

    def new_identity(self) -> dict[str, Any]:
        return self._call({"operation": "new_identity"})

    def discover(self, access_token: str) -> list[dict[str, Any]]:
        result = self._call({"operation": "discover", "accessToken": access_token})
        return result["hosts"]

    def operate(
        self,
        access_token: str,
        environment_id: str,
        identity: dict[str, Any],
        session: dict[str, Any] | None,
        operation: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if operation not in {
            "inspect",
            "start",
            "poll",
            "complete",
            "cancel",
            "logout",
        }:
            raise ValueError("Unsupported T3 device operation")
        return self._call(
            {
                "operation": "operate",
                "accessToken": access_token,
                "environmentId": environment_id,
                "identity": identity,
                "session": session,
                "action": operation,
                "payload": payload or {},
            }
        )

    def _call(self, request: dict[str, Any]) -> dict[str, Any]:
        try:
            completed = subprocess.run(
                [self._node, self._script],
                input=json.dumps(request),
                text=True,
                capture_output=True,
                check=False,
                timeout=self._timeout,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise RemoteError(
                "offline", "Could not reach the T3 device transport."
            ) from None
        try:
            response = json.loads(completed.stdout)
        except (json.JSONDecodeError, TypeError):
            raise RemoteError(
                "protocol", "T3 device transport returned an invalid response."
            ) from None
        if completed.returncode or not isinstance(response, dict):
            raise RemoteError("protocol", "T3 device transport failed safely.")
        if response.get("error"):
            error = response["error"]
            code = error.get("code") if isinstance(error, dict) else None
            if code not in {
                "approval_required",
                "offline",
                "unauthorized",
                "unsupported",
                "protocol",
            }:
                code = "protocol"
            approval_code = (
                error.get("approval_code") if isinstance(error, dict) else None
            )
            message = {
                "approval_required": "Approve this device in the T3 host's Sharing & access settings.",
                "offline": "The T3 host is offline or unreachable.",
                "unauthorized": "T3 authorization is missing, expired, or was rejected.",
                "unsupported": "The T3 host does not support this managed device operation.",
                "protocol": "T3 returned an unexpected response.",
            }[code]
            if not isinstance(approval_code, str) or not re.fullmatch(
                r"[A-Z0-9]{4}-[A-Z0-9]{4}", approval_code
            ):
                approval_code = None
            raise RemoteError(
                code,
                message,
                approval_code if code == "approval_required" else None,
            )
        result = response.get("result")
        if not isinstance(result, dict):
            raise RemoteError(
                "protocol", "T3 device transport returned malformed data."
            )
        return result


class AccessClient:
    """Terminal access to a device reached through a one-time T3 Pairing URL.

    The pairing exchange and every command run inside the packaged Node wire client, so the
    Factory Backend never handles the pairing credential itself.
    """

    def __init__(self, *, node: str = "node", timeout: float = 280) -> None:
        self._node = node
        self._timeout = timeout
        self._script = str(files(__package__).joinpath("access.mjs"))

    def probe(
        self,
        pairing_url: str,
        *,
        allow_loopback: bool = False,
        tailnet_origin: str | None = None,
    ) -> dict[str, Any]:
        """`tailnet_origin` is the plain-HTTP origin the Factory Host has verified; HTTPS needs none."""
        return self._call(
            {
                "operation": "probe",
                "pairingUrl": pairing_url,
                "allowLoopback": allow_loopback,
                "tailnetOrigin": tailnet_origin,
            },
            timeout=120,
        )

    def run(
        self,
        origin: str,
        identity: dict[str, Any],
        session: dict[str, Any] | None,
        command: str,
        *,
        timeout: int = 180,
        allow_loopback: bool = False,
        tailnet_origin: str | None = None,
    ) -> dict[str, Any]:
        return self._call(
            {
                "operation": "run",
                "origin": origin,
                "identity": identity,
                "session": session,
                "command": command,
                "timeout": timeout * 1000,
                "allowLoopback": allow_loopback,
                "tailnetOrigin": tailnet_origin,
            },
            timeout=timeout + 45,
        )

    def _call(self, request: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any]:
        try:
            completed = subprocess.run(
                [self._node, self._script],
                input=json.dumps(request),
                text=True,
                capture_output=True,
                check=False,
                timeout=timeout or self._timeout,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise RemoteError("offline", "Could not reach the T3 device transport.") from None
        try:
            response = json.loads(completed.stdout)
        except (json.JSONDecodeError, TypeError):
            raise RemoteError("protocol", "T3 device transport returned an invalid response.") from None
        if completed.returncode or not isinstance(response, dict):
            raise RemoteError("protocol", "T3 device transport failed safely.")
        if response.get("error"):
            error = response["error"]
            code = error.get("code") if isinstance(error, dict) else None
            if code not in {"approval_required", "offline", "unauthorized", "unsupported", "protocol"}:
                code = "protocol"
            message = {
                "approval_required": "Approve this device in T3 Code's Sharing & access settings.",
                "offline": "The device is offline or its Pairing URL is unreachable.",
                "unauthorized": "Factory's T3 access to the device expired. Add the device again with a new Pairing URL.",
                "unsupported": "The device does not support T3 terminal access.",
                "protocol": "T3 returned an unexpected response.",
            }[code]
            raise RemoteError(code, message)
        result = response.get("result")
        if not isinstance(result, dict):
            raise RemoteError("protocol", "T3 device transport returned malformed data.")
        return result


__all__ = ["AccessClient", "DeviceClient", "RemoteError"]
