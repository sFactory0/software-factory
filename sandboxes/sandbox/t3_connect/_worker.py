"""Explicitly started reconciliation worker for durable T3 Connect operations."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any

from . import _state
from ._models import ConnectState, now_iso
from ._profiles import resolve_link_profile
from ._service import _clear_account


def _expired(raw: str | None, epoch: float) -> bool:
    if not raw:
        return False
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return datetime.fromtimestamp(epoch, timezone.utc) >= value
    except (ValueError, TypeError):
        return True


class ConnectWorker:
    """Serializes protocol calls and fences writes against concurrent user intents."""

    def __init__(self, store: Any, protocol: Any, adapter: Any, *, clock=time.time,
                 stopping=lambda: False):
        self.store, self.protocol, self.adapter, self.clock = store, protocol, adapter, clock
        self._lock = threading.Lock()
        self.stopping = stopping

    def step(self) -> None:
        if not self._lock.acquire(blocking=False):
            return
        try:
            self._poll_login()
            self._reconcile_links()
        finally:
            self._lock.release()

    def _poll_login(self) -> None:
        state = _state.read(self.store)
        attempt = state.attempt
        if not attempt or attempt.status != "pending":
            return
        if not attempt.device_code:
            try:
                started = self.protocol.device_authorization()
            except Exception:
                self._update_attempt(attempt.id, lambda a: a.model_copy(update={"status": "error", "error": "Could not start sign-in."}))
                return
            expires = datetime.fromtimestamp(self.clock() + started.expires_in, timezone.utc).isoformat()
            self._update_attempt(attempt.id, lambda a: a.model_copy(update={
                "device_code": started.device_code, "user_code": started.user_code,
                "verification_url": started.verification_uri_complete or started.verification_uri,
                "expires_at": expires, "poll_interval": started.interval,
                "next_poll_at": self.clock() + started.interval,
            }))
            return
        if _expired(attempt.expires_at, self.clock()):
            self._update_attempt(attempt.id, lambda a: a.model_copy(update={"status": "expired", "device_code": None}))
            return
        if self.clock() < attempt.next_poll_at:
            return
        try:
            token = self.protocol.poll_once(attempt.device_code)
        except Exception as exc:
            # Pending and transient OAuth results are retried; terminal categories are safe to report.
            if exc.__class__.__name__ in {"AuthorizationPending", "AuthorizationSlowDown"}:
                slow = 5 if exc.__class__.__name__ == "AuthorizationSlowDown" else 0
                self._update_attempt(attempt.id, lambda a: a.model_copy(update={
                    "poll_interval": a.poll_interval + slow,
                    "next_poll_at": self.clock() + a.poll_interval + slow}))
                return
            category = getattr(getattr(exc, "category", None), "value", "")
            if category == "transient":
                self._update_attempt(attempt.id, lambda a: a.model_copy(update={"next_poll_at": self.clock() + a.poll_interval}))
                return
            self._update_attempt(attempt.id, lambda a: a.model_copy(update={"status": "expired" if category == "auth" else "error", "error": "Sign-in could not be completed.", "device_code": None}))
            return
        user_id = getattr(token, "user_id", None)
        if not user_id:
            self._update_attempt(attempt.id, lambda a: a.model_copy(update={"status": "error", "error": "Sign-in did not provide an account identity.", "device_code": None}))
            return

        def save(state: ConnectState) -> ConnectState:
            if not state.attempt or state.attempt.id != attempt.id or state.attempt.status != "pending":
                return state
            if state.account_user_id and state.account_user_id != user_id:
                state.attempt.status = "error"
                state.attempt.error = "Disconnect the current account before switching accounts."
                state.attempt.device_code = None
                return state
            state.account_user_id = user_id
            state.account_email = token.identity if "@" in (token.identity or "") else None
            state.access_token = token.access_token
            state.refresh_token = token.refresh_token or state.refresh_token
            state.token_expires_at = self.clock() + token.expires_in
            state.token_retry_at = 0
            state.refresh_failures = 0
            state.reauth_required = False
            state.attempt.status = "success"
            state.attempt.device_code = None
            return state
        _state.modify(self.store, save)

    def _update_attempt(self, attempt_id: str, transform) -> None:
        def update(state: ConnectState) -> ConnectState:
            if state.attempt and state.attempt.id == attempt_id and state.attempt.status == "pending":
                state.attempt = transform(state.attempt)
            return state
        _state.modify(self.store, update)

    def _access_token(self) -> str | None:
        from ._account_access import serialized
        with serialized(self.store):
            return self._access_token_serialized()

    def _access_token_serialized(self) -> str | None:
        state = _state.read(self.store)
        if not state.account_user_id or state.reauth_required or self.clock() < state.token_retry_at:
            return None
        if state.token_expires_at > self.clock() + 60:
            return state.access_token
        if not state.refresh_token:
            self._mark_reauth()
            return None
        try:
            token = self.protocol.refresh_token(state.refresh_token)
        except Exception as exc:
            if getattr(getattr(exc, "category", None), "value", None) == "auth":
                self._mark_reauth()
            else:
                def backoff(current):
                    current.refresh_failures += 1
                    current.token_retry_at = self.clock() + min(60, 2 ** min(current.refresh_failures, 6))
                    if current.refresh_failures >= 3:
                        for row in current.links:
                            if row.desired and row.status == "linking" and not row.remote_id and not row.creation_started:
                                row.status, row.error_code = "error", "transient"
                                row.error = "Account renewal is temporarily unavailable. Retry linking later."
                                row.updated_at = now_iso()
                    return current
                _state.modify(self.store, backoff)
            return None
        # Serialized worker plus conditional refresh-token compare prevents stale rotation writes.
        def save(current: ConnectState) -> ConnectState:
            if current.account_user_id != state.account_user_id or current.refresh_token != state.refresh_token:
                return current
            current.access_token = token.access_token
            current.refresh_token = token.refresh_token or state.refresh_token
            current.token_expires_at = self.clock() + token.expires_in
            current.reauth_required = False
            current.token_retry_at = 0
            current.refresh_failures = 0
            return current
        updated = _state.modify(self.store, save)
        return updated.access_token if updated.account_user_id == state.account_user_id else None

    def _mark_reauth(self) -> None:
        _state.modify(self.store, lambda state: state.model_copy(update={"reauth_required": True}))

    def _reconcile_links(self) -> None:
        self._migrate_default_profiles()
        state = _state.read(self.store)
        if not state.account_user_id:
            return
        token = self._access_token()
        if not token:
            return
        ordered = sorted(state.links, key=lambda row: (row.desired and row.status != "unlinking", row.updated_at))
        for snapshot in ordered:
            if self.stopping():
                break
            link = _state.read(self.store).links
            current = next((item for item in link if item.sandbox_id == snapshot.sandbox_id), None)
            if current is None or self.clock() < current.next_retry_at:
                continue
            if current.status == "linked" and current.desired and current.remote_id:
                try:
                    alive = self.adapter.is_running(current.sandbox_id, current.profile)
                except Exception:
                    continue
                if not alive:
                    self._save_link(current.sandbox_id, current.generation,
                        lambda row: self._mark_unlinking(row))
                    current.desired = False
                    current.status = "unlinking"
                    self._reconcile_cleanup(current, token)
                else:
                    self._save_link(current.sandbox_id, current.generation,
                        lambda row: setattr(row, "next_retry_at", self.clock() + 30))
                continue
            if not current.desired or current.cleanup_before_retry or current.remote_id or current.creation_started:
                self._reconcile_cleanup(current, token)
                continue
            if current.status in {"capacity", "error", "linked"}:
                continue
            self._reconcile_link(current, token)
        self._finish_disconnect_if_clean()

    def _migrate_default_profiles(self) -> None:
        state = _state.read(self.store)
        if not any(row.profile == "default" for row in state.links):
            return
        resolved = resolve_link_profile("default")
        if resolved == "default" or resolved is None:
            return

        def migrate(current: ConnectState) -> ConnectState:
            for row in current.links:
                if row.profile == "default":
                    row.profile = resolved
            return current
        _state.modify(self.store, migrate)

    def _reconcile_cleanup(self, link, token: str) -> None:
        if link.creation_started and not link.remote_id:
            try:
                remote = self.protocol.list_links(token)
            except Exception as exc:
                self._record_failure(link, exc, cleanup=True)
                return
            match = next((entry for entry in remote if entry.get("environmentId") == link.environment_id), None)
            if match is not None:
                env_id = str(match.get("environmentId"))
                self._save_link(link.sandbox_id, link.generation, lambda row: self._own_remote(row, env_id))
                link.remote_id = env_id
            else:
                # A successful account-scoped listing proves no registration was created.
                self._save_link(link.sandbox_id, link.generation, lambda row: self._reset_create(row))
                if link.desired and not link.cleanup_before_retry and link.status == "linking":
                    self._reconcile_link(link, token)
                return
        if not link.remote_id:
            if link.cleanup_before_retry:
                self._save_link(link.sandbox_id, link.generation, self._post_retry_cleanup)
            return
        try:
            if not link.remote_revoked:
                self.protocol.delete_link(token, link.remote_id)
                self._save_link(link.sandbox_id, link.generation,
                    lambda row: setattr(row, "remote_revoked", True))
            try:
                self.adapter.clear_config(link.sandbox_id, link.profile)
            except Exception:
                # Only confirmed absence makes sandbox-side cleanup unnecessary.
                if self.adapter.is_running(link.sandbox_id, link.profile):
                    raise
        except Exception as exc:
            self._record_failure(link, exc, cleanup=True)
            return
        self._save_link(link.sandbox_id, link.generation, self._post_retry_cleanup)

    def _reconcile_link(self, link, token: str) -> None:
        try:
            if not self.adapter.is_running(link.sandbox_id, link.profile):
                self._save_link(link.sandbox_id, link.generation, lambda row: self._mark_unlinked(row))
                return
            details = self.adapter.describe(link.sandbox_id, link.profile)
            environment_id = str(details["environment_id"])
            if any(row.sandbox_id != link.sandbox_id and row.environment_id == environment_id and
                   (row.remote_id or row.creation_started) for row in _state.read(self.store).links):
                from ._protocol import ProtocolError, ErrorCategory
                raise ProtocolError(ErrorCategory.FATAL, "duplicate sandbox identity")
            self._save_link(link.sandbox_id, link.generation, lambda row: self._prepare_create(row, environment_id))
            latest = next((item for item in _state.read(self.store).links if item.sandbox_id == link.sandbox_id), None)
            if latest is None or latest.generation != link.generation or not latest.desired:
                return
            challenge = self.protocol.create_challenge(token, managed_tunnels_enabled=True,
                notifications_enabled=True, live_activities_enabled=True)
            port = int(details["port"])
            endpoint_url = f"http://127.0.0.1:{port}"
            proof_payload = {
                "challenge": challenge["challenge"],
                "relayIssuer": self.protocol.relay_url,
                "endpoint": {"httpBaseUrl": endpoint_url, "wsBaseUrl": f"ws://127.0.0.1:{port}", "providerKind": "cloudflare_tunnel"},
                "origin": {"localHttpHost": "127.0.0.1", "localHttpPort": port},
            }
            proof = self.adapter.link_proof(link.sandbox_id, link.profile, proof_payload)
            created = self.protocol.create_link(token, proof, notifications_enabled=True,
                live_activities_enabled=True, managed_tunnels_enabled=True)
            remote_id = str(created["environmentId"])
            account = _state.read(self.store).account_user_id
            if remote_id != environment_id or created.get("cloudUserId") != account:
                from ._protocol import ProtocolError, ErrorCategory
                raise ProtocolError(ErrorCategory.FATAL, "link response identity")
            # Store ownership before applying sandbox config; a config failure must revoke it.
            if not self._save_link(link.sandbox_id, link.generation, lambda row: self._own_remote(row, remote_id)):
                self.protocol.delete_link(token, remote_id)
                return
            config = {
                "relayUrl": self.protocol.relay_url,
                "relayIssuer": created["relayIssuer"],
                "cloudUserId": created["cloudUserId"],
                "environmentCredential": created["environmentCredential"],
                "cloudMintPublicKey": created["cloudMintPublicKey"],
                "endpointRuntime": created.get("endpointRuntime"),
            }
            self.adapter.apply_config(link.sandbox_id, link.profile, config)
            self._save_link(link.sandbox_id, link.generation, lambda row: self._mark_linked(row))
        except Exception as exc:
            self._record_failure(link, exc)

    @staticmethod
    def _prepare_create(row, environment_id):
        row.environment_id = environment_id
        row.creation_started = True
        row.status = "linking"

    @staticmethod
    def _own_remote(row, remote_id):
        row.remote_id = remote_id
        row.remote_revoked = False

    @staticmethod
    def _reset_create(row):
        row.creation_started = False
        row.environment_id = None
        row.remote_id = None
        if not row.desired and not row.cleanup_before_retry:
            row.status = "unlinked"

    @staticmethod
    def _mark_linked(row):
        row.creation_started = False
        row.status = "linked"
        row.error = row.error_code = None
        row.next_retry_at = 0
        row.updated_at = now_iso()

    @staticmethod
    def _mark_unlinked(row):
        row.desired = False
        row.status = "unlinked"
        row.creation_started = False
        row.remote_id = None
        row.environment_id = None

    @staticmethod
    def _mark_unlinking(row):
        row.desired = False
        row.status = "unlinking"
        row.updated_at = now_iso()

    @staticmethod
    def _post_retry_cleanup(row):
        row.remote_id = None
        row.remote_revoked = False
        row.creation_started = False
        row.environment_id = None
        row.next_retry_at = 0
        row.cleanup_attempts = 0
        if row.cleanup_before_retry:
            row.cleanup_before_retry = False
            if row.desired and row.retries < 3:
                row.status = "linking"
            else:
                row.status = "error"
        elif not row.desired:
            row.status = "unlinked"
        row.updated_at = now_iso()

    def _record_failure(self, link, exc, cleanup=False):
        category = getattr(getattr(exc, "category", None), "value", "transient")
        capacity = category == "capacity"
        auth = category == "auth"
        if auth:
            self._mark_reauth()
        def update(row):
            row.error_code = category if category in {"capacity", "auth", "transient", "fatal"} else "transient"
            row.error = "Account authorization is required." if auth else ("Account link limit reached." if capacity else "T3 Connect operation failed.")
            if cleanup:
                row.status = "unlinking"
                row.cleanup_attempts += 1
                row.next_retry_at = self.clock() + min(60, 2 ** min(row.cleanup_attempts, 6))
                row.updated_at = now_iso()
                return
            row.retries += 1
            row.next_retry_at = self.clock() + min(30, 2 ** row.retries)
            if capacity:
                row.status = "capacity"
            elif row.remote_id:
                row.cleanup_before_retry = True
                row.status = "unlinking"
            elif row.retries >= 3 or category == "fatal":
                row.status = "error"
            else:
                row.status = "linking"
            row.updated_at = now_iso()
        self._save_link(link.sandbox_id, link.generation, update)

    def _save_link(self, sandbox_id, generation, mutate) -> bool:
        saved = [False]
        def update(state):
            row = next((item for item in state.links if item.sandbox_id == sandbox_id), None)
            if row is None or row.generation != generation:
                return state
            mutate(row)
            saved[0] = True
            return state
        _state.modify(self.store, update)
        return saved[0]

    def _finish_disconnect_if_clean(self):
        def update(state):
            if state.disconnect_pending and not any(item.remote_id or item.creation_started for item in state.links):
                _clear_account(state)
            return state
        _state.modify(self.store, update)


def start_worker(store, *, protocol=None, adapter=None, interval_secs: float = 2.0, clock=time.time):
    """Starts the background worker and returns its stop function; imports are inert."""
    if protocol is None:
        protocol = _build_protocol()
    if adapter is None:
        from ._dispatch import default_adapter
        adapter = default_adapter(store)
    halted = threading.Event()
    worker = ConnectWorker(store, protocol, adapter, clock=clock, stopping=halted.is_set)

    def run() -> None:
        while not halted.wait(interval_secs):
            try:
                from sandbox.deployments import activity
                with activity("T3 Connect reconciliation"):
                    worker.step()
            except Exception:
                # Never surface raw provider or sandbox errors in logs/API state.
                continue

    thread = threading.Thread(target=run, name="t3-connect-worker", daemon=True)
    thread.start()

    def stop() -> None:
        halted.set()
        thread.join()
        close = getattr(protocol, "close", None)
        if callable(close):
            close()

    return stop


def _build_protocol():
    from ._protocol import T3ConnectProtocol
    return T3ConnectProtocol()

