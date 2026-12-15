"""Codex's LoginFlow: a device-code sign-in run by a background worker and published through the Sign-in store.

``begin`` opens the login hold and queues one worker per attempt in this process. ``poll`` and ``cancel`` read and
end the attempt. The Factory Host keeps the auth file only after ``publish_login`` accepts it.
"""

from __future__ import annotations

import threading
from typing import Any, Callable, Mapping

from sandbox.sign_ins import NoSignInAvailable

from ._worker import AUTH_FILE, run_login, tokens_present

CHECK_SECONDS = 60
START_FAILED = "Codex sign-in could not start. Retry the login."
NO_PASTED_CODE = "Codex signs in with a device code. Open the sign-in page and enter the code it shows."


def start_daemon(target: Callable[..., None], *args: Any) -> None:
    threading.Thread(target=target, args=args, name="codex-login", daemon=True).start()


def check_stored_copy(signs: Any, sign_in: dict, valid: Callable[[Mapping[str, bytes]], bool]) -> dict:
    """Verify the saved copy's shape under a short lease. Nothing is rotated, so nothing is saved back."""
    try:
        lease = signs.lease(sign_in["provider"], consumer_kind="host_refresh", consumer_label="Sign-in check",
                            selection=sign_in["id"], ttl_seconds=CHECK_SECONDS)
    except NoSignInAvailable as exc:
        raise RuntimeError(f"Sign-in is not available to check ({exc.reason.replace('_', ' ')})") from None
    try:
        intact = valid(lease.files)
    finally:
        lease.release()
    if not intact:
        return signs.mark_sign_in_required(sign_in["id"])
    return signs.account(sign_in["account_id"])


class CodexFlow:
    """The Codex LoginFlow. ``start`` runs a worker; the default starts a daemon thread, tests pass a stand-in."""

    provider = "codex"

    def __init__(self, start: Callable[..., None] = start_daemon) -> None:
        self._start = start
        self._lock = threading.Lock()
        self._running: set[str] = set()

    def begin(self, signs: Any, sign_in: dict) -> dict:
        attempt = signs.begin_login(sign_in["id"])
        # Only a freshly opened attempt gets a worker; a repeated begin returns the live attempt as it is.
        if attempt["status"] != "starting" or not self._claim(attempt["id"]):
            return attempt
        try:
            self._start(self._work, signs, sign_in["id"], attempt["id"])
        except Exception:
            self._release(attempt["id"])
            signs.fail_login(sign_in["id"], attempt["id"], START_FAILED)
            raise RuntimeError(START_FAILED) from None
        return attempt

    def poll(self, signs: Any, sign_in: dict) -> dict | None:
        return signs.login_attempt(sign_in["id"])

    def submit_code(self, signs: Any, sign_in: dict, code: str) -> dict:
        raise ValueError(NO_PASTED_CODE)

    def cancel(self, signs: Any, sign_in: dict) -> dict | None:
        return signs.cancel_login(sign_in["id"])

    def check(self, signs: Any, sign_in: dict) -> dict:
        return check_stored_copy(signs, sign_in, lambda files: tokens_present(files.get(AUTH_FILE)))

    def _claim(self, attempt_id: str) -> bool:
        with self._lock:
            if attempt_id in self._running:
                return False
            self._running.add(attempt_id)
            return True

    def _release(self, attempt_id: str) -> None:
        with self._lock:
            self._running.discard(attempt_id)

    def _work(self, signs: Any, sign_in_id: str, attempt_id: str) -> None:
        try:
            run_login(signs, sign_in_id, attempt_id)
        finally:
            self._release(attempt_id)


FLOW = CodexFlow()
