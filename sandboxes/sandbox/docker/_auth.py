"""Docker browser sign-in and the Host-held OAuth session for Docker Cloud Sandboxes (ADR 0210).

Docker publishes a device-code flow for its public client. Factory stores the
refreshable session in Host Configuration, never sends it to a sandbox, and
refreshes it on demand so a launch does not depend on a browser being open.
"""

from __future__ import annotations

import base64
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Callable, Mapping

from ._client import DockerClient
from ._errors import DockerAuthError, DockerUnavailable

CONNECTION_KEY = "docker_connection"
DEVICE_CODE_URL = "https://login.docker.com/oauth/device/code"
TOKEN_URL = "https://login.docker.com/oauth/token"
PAT_TOKEN_URL = "https://hub.docker.com/v2/auth/token"
OAUTH_CLIENT_ID = "2bWfWPObTmS7HhhxdE9jmbwXO53MPB4U"
OAUTH_AUDIENCE = "https://hub.docker.com"
OAUTH_SCOPE = "openid profile offline_access"
REFRESH_SKEW_SECONDS = 60
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"

FormTransport = Callable[[str, Mapping[str, str]], tuple[int, Any]]

_PENDING_LOCK = threading.Lock()
_PENDING: dict[str, Any] = {}


@dataclass(frozen=True)
class DockerConnection:
    """One saved Docker session; only the Host reads the token fields."""

    account: str
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_at: float
    scope: str = OAUTH_SCOPE
    registry_token: str = field(default="", repr=False)

    @classmethod
    def from_json(cls, raw: str | None) -> "DockerConnection | None":
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        access = str(data.get("access_token") or "")
        refresh = str(data.get("refresh_token") or "")
        if not access:
            return None
        try:
            expires_at = float(data.get("expires_at") or 0)
        except (TypeError, ValueError):
            expires_at = 0.0
        return cls(
            account=str(data.get("account") or "Docker account"),
            access_token=access,
            refresh_token=refresh,
            expires_at=expires_at,
            scope=str(data.get("scope") or OAUTH_SCOPE),
            registry_token=str(data.get("registry_token") or ""),
        )

    def to_json(self) -> str:
        return json.dumps(
            {
                "account": self.account,
                "access_token": self.access_token,
                "refresh_token": self.refresh_token,
                "expires_at": self.expires_at,
                "scope": self.scope,
                "registry_token": self.registry_token,
            },
            separators=(",", ":"),
        )

    def public_view(self) -> dict[str, Any]:
        return {
            "connected": True,
            "account": self.account,
            "expires_at": _iso_time(self.expires_at),
            "scope": self.scope,
        }


def _iso_time(timestamp: float | None) -> str | None:
    """The API's expiry shape; never expose a raw epoch or a token."""
    if not timestamp or timestamp <= 0:
        return None
    return datetime.fromtimestamp(timestamp, UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _jwt_claims(token: str) -> dict[str, Any]:
    """Read unverified claims for display and expiry; the token is never logged."""
    try:
        payload = token.split(".")[1]
        padded = payload + "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    except Exception:  # noqa: BLE001 - a non-JWT token is still a usable credential
        return {}
    return data if isinstance(data, dict) else {}


_HUB_CLAIM = "https://hub.docker.com"
_PLACEHOLDER_ACCOUNT = "Docker account"


def _account_from_claims(claims: Mapping[str, Any]) -> str | None:
    """The Docker Hub username from the top-level or namespaced Hub profile claim, when present."""
    hub = claims.get(_HUB_CLAIM)
    sources = [hub] if isinstance(hub, Mapping) else []
    sources.append(claims)
    for source in sources:
        for key in ("username", "preferred_username", "name", "email"):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _account_name(token: str) -> str:
    return _account_from_claims(_jwt_claims(token)) or _PLACEHOLDER_ACCOUNT


def _expiry(token: str, expires_in: Any) -> float:
    claim = _jwt_claims(token).get("exp")
    if isinstance(claim, (int, float)) and claim > 0:
        return float(claim)
    try:
        return time.time() + float(expires_in or 0)
    except (TypeError, ValueError):
        return time.time()


def form_transport(url: str, form: Mapping[str, str]) -> tuple[int, Any]:
    """POST an OAuth form; Docker's pending and error replies are HTTP 400 bodies."""
    body = urllib.parse.urlencode(dict(form)).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "Cache-Control": "no-store",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")
        except ValueError:
            return exc.code, {}
    except (urllib.error.URLError, TimeoutError) as exc:
        raise DockerUnavailable(f"Docker sign-in could not reach login.docker.com: {exc}") from None


def _store():
    from sandbox.host_config import HostConfig

    return HostConfig()


def load_connection() -> DockerConnection | None:
    try:
        connection = DockerConnection.from_json(_store().resolve(CONNECTION_KEY))
    except Exception as exc:  # noqa: BLE001 - a broken Host Configuration must not leak a value
        raise DockerUnavailable("The Docker Connection could not be read.") from exc
    if connection is None or connection.account != _PLACEHOLDER_ACCOUNT:
        return connection
    # A session saved before the namespaced Hub claim was read still knows its username in its token.
    username = _account_from_claims(_jwt_claims(connection.access_token))
    return replace(connection, account=username) if username else connection


def save_connection(connection: DockerConnection) -> None:
    _store().save(CONNECTION_KEY, connection.to_json())
    _reset_token_source()


def clear_connection() -> None:
    _store().remove(CONNECTION_KEY)
    _reset_token_source()


def _reset_token_source() -> None:
    """Drop the process-wide access-token cache after a reconnect or disconnect."""
    global _TOKEN_SOURCE
    _TOKEN_SOURCE = None


def connection_status() -> dict[str, Any]:
    try:
        connection = load_connection()
    except DockerUnavailable:
        return {"connected": False, "account": None, "expires_at": None, "scope": None}
    return connection.public_view() if connection else {
        "connected": False, "account": None, "expires_at": None, "scope": None,
    }


def refresh_connection(
    connection: DockerConnection,
    *,
    transport: FormTransport = form_transport,
) -> DockerConnection:
    """Exchange the refresh token; a rejected grant needs a new browser sign-in."""
    if not connection.refresh_token:
        raise DockerAuthError("The Docker Connection expired. Sign in with Docker again.")
    status, payload = transport(
        TOKEN_URL,
        {
            "grant_type": "refresh_token",
            "refresh_token": connection.refresh_token,
            "client_id": OAUTH_CLIENT_ID,
        },
    )
    if status >= 400 or not isinstance(payload, Mapping) or payload.get("error"):
        raise DockerAuthError("The Docker Connection was rejected. Sign in with Docker again.")
    access = str(payload.get("access_token") or "")
    token_type = str(payload.get("token_type") or "").lower()
    if not access or token_type != "bearer":
        raise DockerAuthError("Docker returned an invalid refreshed session. Sign in again.")
    return DockerConnection(
        account=_account_from_claims(_jwt_claims(access)) or connection.account,
        access_token=access,
        refresh_token=str(payload.get("refresh_token") or connection.refresh_token),
        expires_at=_expiry(access, payload.get("expires_in")),
        scope=str(payload.get("scope") or connection.scope),
        registry_token=connection.registry_token,
    )


class DockerTokenSource:
    """A callable returning a current access token; refresh is saved for the next launch."""

    def __init__(
        self,
        *,
        load: Callable[[], DockerConnection | None] = load_connection,
        save: Callable[[DockerConnection], None] = save_connection,
        transport: FormTransport = form_transport,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._load = load
        self._save = save
        self._transport = transport
        self._clock = clock
        self._cached: tuple[str, float] | None = None

    def __call__(self) -> str:
        now = self._clock()
        if self._cached and self._cached[1] - REFRESH_SKEW_SECONDS > now:
            return self._cached[0]
        connection = self._load()
        if connection is not None:
            if connection.expires_at - REFRESH_SKEW_SECONDS <= now:
                connection = refresh_connection(connection, transport=self._transport)
                self._save(connection)
            self._cached = (connection.access_token, connection.expires_at)
            return connection.access_token
        pat_token = self._pat_token(now)
        if pat_token:
            return pat_token
        raise DockerAuthError(
            "No Docker Connection is saved. Sign in with Docker in Factory Settings > Connections."
        )

    def _pat_token(self, now: float) -> str | None:
        """Local and recovery input only; the PAT is exchanged and never stored."""
        import os

        username = (os.environ.get("DOCKER_ID") or "").strip()
        pat = (os.environ.get("DOCKER_PAT") or "").strip()
        if not username or not pat:
            return None
        status, payload = self._transport(PAT_TOKEN_URL, {"identifier": username, "secret": pat})
        if status >= 400 or not isinstance(payload, Mapping):
            raise DockerAuthError("Docker rejected DOCKER_ID and DOCKER_PAT.")
        access = str(payload.get("access_token") or "")
        if not access:
            raise DockerAuthError("Docker did not return an access token for DOCKER_ID and DOCKER_PAT.")
        self._cached = (access, _expiry(access, payload.get("expires_in")))
        return access


def verify_connection(connection: DockerConnection) -> None:
    """Prove Cloud Sandboxes access before showing Connected."""
    client = DockerClient(lambda: connection.access_token)
    try:
        client.list_sandboxes(page_size=1)
    except DockerAuthError:
        raise
    except Exception as exc:  # noqa: BLE001 - any refusal means the connection is not usable
        raise DockerAuthError(f"Docker Cloud rejected this connection: {exc}") from None


def token_source() -> DockerTokenSource:
    """The process-wide token source used by launch, status and termination."""
    global _TOKEN_SOURCE
    if _TOKEN_SOURCE is None:
        _TOKEN_SOURCE = DockerTokenSource()
    return _TOKEN_SOURCE


_TOKEN_SOURCE: DockerTokenSource | None = None


# -- browser sign-in ------------------------------------------------------


def start_device_flow(*, transport: FormTransport = form_transport) -> dict[str, Any]:
    """Ask Docker for a device code and expose only what the operator needs."""
    status, payload = transport(
        DEVICE_CODE_URL,
        {"client_id": OAUTH_CLIENT_ID, "audience": OAUTH_AUDIENCE, "scope": OAUTH_SCOPE},
    )
    if status >= 400 or not isinstance(payload, Mapping):
        raise DockerUnavailable("Docker sign-in is temporarily unavailable.")
    required = ("device_code", "user_code", "verification_uri", "expires_in")
    if any(not payload.get(key) for key in required):
        raise DockerUnavailable("Docker returned an incomplete sign-in request.")
    verification = urllib.parse.urlsplit(str(payload["verification_uri"]))
    if verification.scheme != "https" or verification.hostname != "login.docker.com":
        raise DockerUnavailable("Docker returned an unexpected sign-in address.")
    complete = payload.get("verification_uri_complete")
    if complete:
        parsed_complete = urllib.parse.urlsplit(str(complete))
        if parsed_complete.scheme != "https" or parsed_complete.hostname != "login.docker.com":
            raise DockerUnavailable("Docker returned an unexpected sign-in address.")
    interval = int(payload.get("interval") or 5)
    pending = {
        "device_code": str(payload["device_code"]),
        "user_code": str(payload["user_code"]),
        "verification_uri": str(payload["verification_uri"]),
        "verification_uri_complete": complete,
        "expires_at": time.time() + int(payload["expires_in"]),
        "interval": max(interval, 1),
        "next_poll_at": time.time() + max(interval, 1),
    }
    with _PENDING_LOCK:
        _PENDING.clear()
        _PENDING.update(pending)
    return public_pending()


def public_pending() -> dict[str, Any]:
    with _PENDING_LOCK:
        if not _PENDING:
            return {"pending": None}
        return {
            "pending": {
                "user_code": _PENDING["user_code"],
                "verification_uri": _PENDING["verification_uri"],
                "verification_uri_complete": _PENDING.get("verification_uri_complete"),
                "expires_at": _iso_time(_PENDING["expires_at"]),
                "interval": _PENDING["interval"],
            }
        }


def poll_device_flow(*, transport: FormTransport = form_transport) -> dict[str, Any]:
    """One poll; the Dashboard calls this on the returned interval."""
    with _PENDING_LOCK:
        pending = dict(_PENDING)
    if not pending:
        raise KeyError("no pending Docker sign-in")
    now = time.time()
    if now >= pending["expires_at"]:
        cancel_device_flow()
        raise TimeoutError("The Docker sign-in expired. Start again.")
    if now < pending["next_poll_at"]:
        return {**public_pending(), "status": "pending"}
    status, payload = transport(
        TOKEN_URL,
        {
            "client_id": OAUTH_CLIENT_ID,
            "grant_type": DEVICE_GRANT,
            "device_code": pending["device_code"],
        },
    )
    error = str(payload.get("error") or "") if isinstance(payload, Mapping) else ""
    if error == "authorization_pending":
        return _still_pending(pending)
    if error == "slow_down":
        return _still_pending(pending, extra=5)
    if error:
        cancel_device_flow()
        raise DockerAuthError("Docker sign-in was denied or expired. Start again.")
    if status >= 400 or not isinstance(payload, Mapping):
        raise DockerUnavailable("Docker sign-in is temporarily unavailable.")
    access = str(payload.get("access_token") or "")
    if not access:
        raise DockerUnavailable("Docker did not return a session.")
    connection = DockerConnection(
        account=_account_name(access),
        access_token=access,
        refresh_token=str(payload.get("refresh_token") or ""),
        expires_at=_expiry(access, payload.get("expires_in")),
        scope=str(payload.get("scope") or OAUTH_SCOPE),
    )
    # The device code is single-use: clear the attempt before verification so a
    # temporary Docker Cloud refusal cannot leave a code that can never complete.
    cancel_device_flow()
    verify_connection(connection)
    save_connection(connection)
    return {"pending": None, "status": "connected", **connection.public_view()}


def _still_pending(pending: Mapping[str, Any], *, extra: int = 0) -> dict[str, Any]:
    with _PENDING_LOCK:
        if _PENDING:
            _PENDING["next_poll_at"] = time.time() + int(pending["interval"]) + extra
    return {**public_pending(), "status": "pending"}


def cancel_device_flow() -> None:
    with _PENDING_LOCK:
        _PENDING.clear()
