"""The Antigravity login flow: a native Google sign-in whose code is pasted back, and recovery after a restart.

``begin`` records the attempt in the Sign-in store, then starts the native worker in the background. The worker
publishes a credential only after its Google identity is verified, so a failed, cancelled or expired attempt keeps the
saved credential. Logins are exported as ``FLOW`` and reached through ``sandbox.sign_ins``.
"""

import threading

from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET
from sandbox.sign_ins import SignIns

from . import _host, _native, _oauth

PROVIDER = "antigravity"
ACTIVE = ("starting", "pending", "saving")
RESTARTED = "The backend restarted. Start a new login attempt."
INTERRUPTED = "The login worker was interrupted. Start a new login attempt."
NOT_STARTED = "The Antigravity login worker could not start. Retry later."
NOT_WAITING = "This login attempt is not waiting for a code."
CHECK_LABEL = "Sign-in check"
# One begin at a time, so a double click cannot start two workers for the same Sign-in.
_begin_lock = threading.Lock()


def _start_worker(*args):
    from sandbox.deployments._admission import start_background

    return start_background(_native.run_login, "Antigravity login", *args)


class AntigravityFlow:
    provider = PROVIDER

    def __init__(self, dispatch=None) -> None:
        self._dispatch = dispatch or _start_worker

    def begin(self, signs, sign_in: dict) -> dict:
        binary = _native.cli_path()
        sign_in_id = sign_in["id"]
        with _begin_lock:
            current = signs.login_attempt(sign_in_id)
            if current and current.get("status") in ACTIVE:
                if _native.is_live(current["id"]):
                    return current
                # Its worker did not survive a restart, so it can never finish.
                signs.fail_login(sign_in_id, current["id"], RESTARTED)
            attempt = signs.begin_login(sign_in_id)
            _native.register(attempt["id"])
            try:
                self._dispatch(signs, sign_in_id, attempt["id"], binary, ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET)
            except Exception:
                _native.unregister(attempt["id"])
                signs.fail_login(sign_in_id, attempt["id"], NOT_STARTED)
                raise ValueError(NOT_STARTED) from None
        return attempt

    def poll(self, signs, sign_in: dict) -> dict | None:
        return signs.login_attempt(sign_in["id"])

    def submit_code(self, signs, sign_in: dict, code: str) -> dict:
        sign_in_id = sign_in["id"]
        attempt = signs.login_attempt(sign_in_id)
        if attempt is None or attempt.get("status") != "pending":
            raise RuntimeError(NOT_WAITING)
        value = _native.submitted_code(code, attempt.get("authorization_url") or "")
        # The store moves the attempt to verification first, so one code is exchanged at most once.
        signs.claim_code_exchange(sign_in_id, attempt["id"])
        try:
            _native.submit(attempt["id"], value)
        except ValueError:
            signs.fail_login(sign_in_id, attempt["id"], INTERRUPTED)
            raise
        return signs.login_attempt(sign_in_id)

    def cancel(self, signs, sign_in: dict) -> dict | None:
        return signs.cancel_login(sign_in["id"])

    def check(self, signs, sign_in: dict) -> dict:
        lease = _host.acquire(signs, sign_in["id"], consumer_label=CHECK_LABEL, ttl_seconds=_host.HOST_TTL_SECONDS)
        try:
            _verify(signs, sign_in, lease)
        finally:
            _host.release(lease)
        return signs.account(sign_in["account_id"])


def _verify(signs, sign_in: dict, lease) -> None:
    """Refresh when due, then confirm the Google identity. A revoked credential marks the Sign-in; a mismatch is refused."""
    try:
        credentials = _host.refreshed(signs, lease)
        subject, _email = _oauth.identity(credentials.access_token)
    except _oauth.AuthenticationRequired:
        signs.mark_sign_in_required(sign_in["id"])
        return
    except ValueError:
        raise RuntimeError("Antigravity could not be checked right now. Try again.") from None
    if sign_in["identity"] is not None and subject != sign_in["identity"]:
        raise RuntimeError("The saved credential is for a different Google account than this card.")


def recover_interrupted_logins(store) -> None:
    """At startup no worker survives: every Antigravity attempt still in flight is failed, so its Sign-in can start again."""
    signs = SignIns(store.database)
    for card in signs.accounts(PROVIDER):
        for sign_in in card["sign_ins"]:
            attempt = sign_in.get("login")
            if attempt and attempt.get("status") in ACTIVE:
                signs.fail_login(sign_in["id"], attempt["id"], RESTARTED)


FLOW = AntigravityFlow()
