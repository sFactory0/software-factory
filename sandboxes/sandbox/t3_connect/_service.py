"""T3 Connect account and sandbox intent transitions."""

from __future__ import annotations

from uuid import uuid4

from ._models import ConnectState, DeviceAttempt, LinkRecord, now_iso, public_attempt, public_link
from ._profiles import resolve_link_profile
from . import _state


def public_view(state: ConnectState) -> dict:
    if state.reauth_required:
        status = "reauth_required"
    elif state.disconnect_pending:
        status = "disconnect_pending"
    else:
        status = "signed_in" if state.account_user_id else "signed_out"
    return {
        "status": status,
        "account": ({"user_id": state.account_user_id, "email": state.account_email} if state.account_user_id else None),
        "attempt": public_attempt(state.attempt),
        "links": [public_link(link) for link in state.links],
    }


def status(store) -> dict:
    return public_view(_state.read(store))


def request_link(store, sandbox_id: str, profile: str | None, enabled: bool, name: str | None = None) -> dict:
    if not sandbox_id or not sandbox_id.strip():
        raise ValueError("Sandbox ID is required.")
    if profile == "all":
        raise ValueError("A specific owning profile is required.")
    profile = resolve_link_profile(profile)
    result: list[LinkRecord] = []

    def update(state: ConnectState) -> ConnectState:
        if enabled and (not state.account_user_id or state.disconnect_pending or state.reauth_required):
            raise RuntimeError("Sign in to T3 Connect before linking a sandbox.")
        link = next((item for item in state.links if item.sandbox_id == sandbox_id), None)
        if link is None:
            link = LinkRecord(sandbox_id=sandbox_id, profile=profile, name=name)
            state.links.append(link)
        else:
            link_profile = resolve_link_profile(link.profile)
            if link_profile != profile and profile is not None:
                raise ValueError("Sandbox profile does not match its managed link.")
            link.profile = link_profile
        if link.desired == enabled and link.status not in {"capacity", "error"}:
            result.append(link.model_copy(deep=True))
            return state
        link.desired = enabled
        link.name = name if name is not None else link.name
        link.status = "linking" if enabled else ("unlinking" if (link.remote_id or link.creation_started) else "unlinked")
        link.error = link.error_code = None
        link.retries = 0
        link.next_retry_at = 0
        link.generation += 1
        link.updated_at = now_iso()
        result.append(link.model_copy(deep=True))
        return state

    _state.modify(store, update)
    return public_link(result[0])


def request_cleanup(store, sandbox_id: str) -> None:
    def update(state: ConnectState) -> ConnectState:
        for link in state.links:
            if link.sandbox_id == sandbox_id:
                link.desired = False
                link.status = "unlinking" if (link.remote_id or link.creation_started) else "unlinked"
                link.generation += 1
                link.next_retry_at = 0
                link.updated_at = now_iso()
        return state
    _state.modify(store, update)


def begin_login(store) -> dict:
    def start(state: ConnectState) -> ConnectState:
        if state.disconnect_pending and not state.reauth_required:
            raise RuntimeError("Finish disconnecting the current account before signing in.")
        if not state.attempt or state.attempt.status != "pending":
            state.attempt = DeviceAttempt(id=uuid4().hex)
        return state
    return public_view(_state.modify(store, start))


def cancel_login(store) -> dict:
    def cancel(state: ConnectState) -> ConnectState:
        if state.attempt and state.attempt.status == "pending":
            state.attempt.status = "cancelled"
            state.attempt.device_code = None
        return state
    return public_view(_state.modify(store, cancel))


def disconnect(store) -> dict:
    def start(state: ConnectState) -> ConnectState:
        state.disconnect_pending = True
        if state.attempt and state.attempt.status == "pending":
            state.attempt.status = "cancelled"
            state.attempt.device_code = None
        for link in state.links:
            link.desired = False
            link.status = "unlinking" if (link.remote_id or link.creation_started) else "unlinked"
            link.generation += 1
            link.next_retry_at = 0
            link.updated_at = now_iso()
        if not any(link.remote_id or link.creation_started for link in state.links):
            _clear_account(state)
        return state
    return public_view(_state.modify(store, start))


def _clear_account(state: ConnectState) -> None:
    state.account_user_id = state.account_email = state.access_token = state.refresh_token = None
    state.token_expires_at = 0
    state.token_retry_at = 0
    state.refresh_failures = 0
    state.disconnect_pending = False
    state.reauth_required = False

