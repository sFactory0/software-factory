"""Browser sign-in for Modal Profiles: create a Modal Token Flow and store the credentials it returns.

Modal's own ``modal token new`` uses the same flow: an anonymous client creates a Token Flow, the operator
authorizes it on modal.com, and the waiting side receives a verified token pair. The flow needs no inbound
callback, so it works when the Factory Backend runs on a Factory Host and the browser runs elsewhere.

Attempts live in memory in the single Factory Backend process. A restart interrupts them, which is the
documented behaviour: the previous stored profile is untouched and the operator starts again. Credentials
are never put on the attempt object or in a response; only the web URL, the short confirmation code and a
fixed status are published.
"""

from __future__ import annotations

import asyncio
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Protocol

from . import _modal_model as model
from ._errors import (
    Conflict,
    Rejected,
    Unavailable,
    UnknownLoginAttempt,
    UnknownProfile,
)
from ._modal_profiles import ModalProfiles

ATTEMPT_TTL = timedelta(minutes=15)
FLOW_START_TIMEOUT = 30
WAIT_SLICE_SECONDS = 30.0
TERMINAL = frozenset({"success", "error", "cancelled", "expired"})


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Token:
    token_id: str = field(repr=False)
    token_secret: str = field(repr=False)
    workspace: str | None = None


class Flow(Protocol):
    """One Modal Token Flow. ``run`` publishes the web URL and any confirmation code, then blocks until it ends."""

    def run(
        self,
        publish_url: Callable[[str], None],
        stop: Callable[[], bool],
        timeout: float,
        publish_code: Callable[[str], None] | None = None,
    ) -> Token | None: ...


class ModalTokenFlow:
    """The production flow adapter, using the same gRPC calls as the pinned Modal CLI's ``modal token new``."""

    def run(
        self,
        publish_url: Callable[[str], None],
        stop: Callable[[], bool],
        timeout: float,
        publish_code: Callable[[str], None] | None = None,
    ) -> Token | None:
        return asyncio.run(self._run(publish_url, stop, timeout, publish_code))

    async def _run(
        self,
        publish_url: Callable[[str], None],
        stop: Callable[[], bool],
        timeout: float,
        publish_code: Callable[[str], None] | None,
    ) -> Token | None:
        import modal
        from modal.client import _Client
        from modal_proto import api_pb2

        deadline = time.monotonic() + timeout
        async with _Client.anonymous(modal.config.config["server_url"]) as client:
            created = await client._stub.TokenFlowCreate(
                api_pb2.TokenFlowCreateRequest(
                    utm_source="software-factory",
                    localhost_port=0,
                    next_url="",
                    expires_in_seconds=0,
                )
            )
            # The confirmation code is not a credential: Modal's CLI prints it for the same confirmation step. It is
            # published first, because the attempt turns "waiting" (and start() returns) only when the URL is published.
            if publish_code is not None and getattr(created, "code", ""):
                publish_code(created.code)
            publish_url(created.web_url)
            while not stop():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                slice_seconds = min(WAIT_SLICE_SECONDS, remaining)
                waited = await client._stub.TokenFlowWait(
                    api_pb2.TokenFlowWaitRequest(
                        token_flow_id=created.token_flow_id,
                        wait_secret=created.wait_secret,
                        timeout=slice_seconds,
                    ),
                    retry=None,
                    timeout=slice_seconds + 5,
                )
                if not waited.timeout:
                    if not waited.token_id or not waited.token_secret:
                        raise RuntimeError(
                            "Modal completed the Token Flow without credentials"
                        )
                    return Token(
                        waited.token_id,
                        waited.token_secret,
                        waited.workspace_username or None,
                    )
        return None


@dataclass
class Attempt:
    id: str
    name: str
    environment: str | None
    replace: bool
    expires_at: datetime
    lock: threading.RLock = field(default_factory=threading.RLock)
    ready: threading.Event = field(default_factory=threading.Event)
    status: str = "starting"
    url: str | None = None
    error: str | None = None
    workspace: str | None = None
    user_code: str | None = None


class ModalLogins:
    def __init__(
        self,
        flow: Flow | None = None,
        *,
        ttl: timedelta = ATTEMPT_TTL,
        now: Callable[[], datetime] = _utc_now,
    ):
        self.flow = flow or ModalTokenFlow()
        self.ttl = ttl
        self.now = now
        self._lock = threading.Lock()
        self._attempts: dict[str, Attempt] = {}
        self._active: str | None = None

    # -- interface ------------------------------------------------------------------------------------------
    def start(
        self,
        profiles: ModalProfiles,
        name: str,
        environment: str | None,
        replace: bool = False,
    ) -> dict:
        name = model.profile_name(name)
        environment = model.environment_name(environment)
        entries = profiles.entries()
        if replace and not any(entry.name == name for entry in entries):
            raise UnknownProfile(name)
        if not replace and any(entry.name == name for entry in entries):
            raise Conflict(
                "A Modal Profile with this name already exists. Names cannot be changed; choose another."
            )
        attempt = self._claim(name, environment, replace)
        threading.Thread(
            target=self._drive,
            args=(attempt, profiles),
            name=f"modal-login-{attempt.id}",
            daemon=True,
        ).start()
        if not attempt.ready.wait(FLOW_START_TIMEOUT):
            self._finish(
                attempt, "error", "Modal did not start the sign-in in time. Try again."
            )
            raise Unavailable("Modal did not start the sign-in in time. Try again.")
        with attempt.lock:
            view = self._view(attempt)
        if view["status"] == "error":
            raise Unavailable(view["error"])
        return view

    def status(self, attempt_id: str) -> dict:
        attempt = self._lookup(attempt_id)
        self._expire_if_needed(attempt)
        with attempt.lock:
            view = self._view(attempt)
        if view["status"] in TERMINAL:
            self._release(attempt)
        return view

    def cancel(self, attempt_id: str) -> dict:
        attempt = self._lookup(attempt_id)
        with attempt.lock:
            if attempt.status not in TERMINAL:
                attempt.status = "cancelled"
                attempt.error = "Modal sign-in cancelled."
                attempt.ready.set()
            view = self._view(attempt)
        self._release(attempt)
        return view

    # -- attempt lifecycle ----------------------------------------------------------------------------------
    def _claim(self, name: str, environment: str | None, replace: bool) -> Attempt:
        with self._lock:
            active = self._attempts.get(self._active or "")
            if active is not None and active.status not in TERMINAL:
                raise Conflict(
                    "A Modal sign-in is already in progress. Finish it or cancel it before starting another."
                )
            self._attempts = {
                key: value
                for key, value in self._attempts.items()
                if value.status not in TERMINAL
            }
            attempt = Attempt(
                id=secrets.token_urlsafe(16),
                name=name,
                environment=environment,
                replace=replace,
                expires_at=self.now() + self.ttl,
            )
            self._attempts[attempt.id] = attempt
            self._active = attempt.id
            return attempt

    def _lookup(self, attempt_id: str) -> Attempt:
        with self._lock:
            attempt = self._attempts.get(attempt_id)
        if attempt is None:
            raise UnknownLoginAttempt(attempt_id)
        return attempt

    def _release(self, attempt: Attempt) -> None:
        with self._lock:
            if self._active == attempt.id:
                self._active = None

    def _expire_if_needed(self, attempt: Attempt) -> None:
        with attempt.lock:
            if (
                attempt.status in {"starting", "waiting"}
                and self.now() >= attempt.expires_at
            ):
                attempt.status = "expired"
                attempt.error = "This Modal sign-in expired. Start again."
                attempt.ready.set()

    def _finish(self, attempt: Attempt, status: str, error: str) -> None:
        with attempt.lock:
            if attempt.status in TERMINAL:
                return
            attempt.status, attempt.error = status, error
            attempt.ready.set()
        self._release(attempt)

    # -- background worker ----------------------------------------------------------------------------------
    def _drive(self, attempt: Attempt, profiles: ModalProfiles) -> None:
        try:
            token = self.flow.run(
                lambda url: self._publish(attempt, url),
                lambda: self._stopped(attempt),
                max(0.0, (attempt.expires_at - self.now()).total_seconds()),
                publish_code=lambda code: self._publish_code(attempt, code),
            )
        except Exception:
            self._finish(
                attempt,
                "error",
                "Modal sign-in could not continue. Try again, or paste a token under Advanced.",
            )
            return
        if token is None:
            with attempt.lock:
                if attempt.status not in TERMINAL:
                    expired = self.now() >= attempt.expires_at
                    attempt.status = "expired" if expired else "error"
                    attempt.error = (
                        "This Modal sign-in expired. Start again."
                        if expired
                        else "Modal sign-in did not complete. Try again."
                    )
                    attempt.ready.set()
            self._release(attempt)
            return
        self._save(attempt, profiles, token)

    def _publish(self, attempt: Attempt, url: str) -> None:
        with attempt.lock:
            if attempt.status == "starting":
                attempt.url, attempt.status = url, "waiting"
                attempt.ready.set()

    def _publish_code(self, attempt: Attempt, code: str) -> None:
        with attempt.lock:
            if attempt.status == "starting":
                attempt.user_code = code

    def _stopped(self, attempt: Attempt) -> bool:
        with attempt.lock:
            if (
                attempt.status in {"starting", "waiting"}
                and self.now() >= attempt.expires_at
            ):
                attempt.status = "expired"
                attempt.error = "This Modal sign-in expired. Start again."
                attempt.ready.set()
            return attempt.status != "waiting"

    def _save(self, attempt: Attempt, profiles: ModalProfiles, token: Token) -> None:
        # Hold the attempt lock across the store write: a cancel either wins before the write starts or waits
        # for the completed save, so a cancelled attempt can never leave hidden credentials behind.
        with attempt.lock:
            if attempt.status != "waiting":
                return
            if self.now() >= attempt.expires_at:
                attempt.status = "expired"
                attempt.error = "This Modal sign-in expired. Start again."
                attempt.ready.set()
            else:
                attempt.status = "saving"
                try:
                    if attempt.replace:
                        profiles.update_token(
                            attempt.name, token.token_id, token.token_secret
                        )
                    else:
                        profiles.add(
                            attempt.name,
                            token.token_id,
                            token.token_secret,
                            attempt.environment,
                        )
                except UnknownProfile:
                    attempt.status, attempt.error = (
                        "error",
                        "The Modal Profile was removed while signing in. Add it again.",
                    )
                except (Rejected, Unavailable, Conflict) as exc:
                    attempt.status, attempt.error = "error", str(exc)
                except Exception:
                    attempt.status = "error"
                    attempt.error = "Modal returned credentials, but they could not be saved. Try again."
                else:
                    attempt.status, attempt.workspace = "success", token.workspace
        self._release(attempt)

    # -- serialization --------------------------------------------------------------------------------------
    def _view(self, attempt: Attempt) -> dict:
        return {
            "id": attempt.id,
            "name": attempt.name,
            "mode": "replace" if attempt.replace else "add",
            "status": attempt.status,
            "url": attempt.url,
            "user_code": attempt.user_code,
            "error": attempt.error,
            "expires_at": attempt.expires_at.astimezone(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
            "workspace": attempt.workspace,
        }


LOGINS = ModalLogins()


def start(
    profiles: ModalProfiles, name: str, environment: str | None, replace: bool = False
) -> dict:
    return LOGINS.start(profiles, name, environment, replace)


def status(attempt_id: str) -> dict:
    return LOGINS.status(attempt_id)


def cancel(attempt_id: str) -> dict:
    return LOGINS.cancel(attempt_id)
