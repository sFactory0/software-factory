"""Claude's LoginFlow: a PKCE sign-in the operator completes by pasting the code, published through the Sign-in store.

``begin`` creates the PKCE pair and keeps its verifier in the store's login secret, never in a view. ``submit_code``
checks the pasted state, exchanges the code once, verifies the result with the Claude CLI, and publishes only then.
"""

from __future__ import annotations

import json
import threading
from typing import Any, Callable, Mapping

from sandbox.sign_ins import NoSignInAvailable

from ._oauth import exchange_code, parse_submitted_code, start_pkce

CREDENTIALS_FILE = ".credentials.json"
CONFIG_FILE = ".claude.json"
IDENTITY_LABEL = "email"
CHECK_SECONDS = 60
PENDING_DETAIL = "Approve access in the browser, then paste the code it shows."
EXCHANGE_FAILED = "Claude sign-in could not complete. Retry the login."
NO_PENDING_CODE = "No Claude sign-in is waiting for a code. Start a new login."


def claude_tokens_present(files: Mapping[str, bytes]) -> bool:
    """True when the stored credentials carry the OAuth access and refresh tokens."""
    try:
        oauth = json.loads(files.get(CREDENTIALS_FILE) or b"{}").get("claudeAiOauth")
    except (ValueError, AttributeError):
        return False
    return isinstance(oauth, dict) and all(
        isinstance(oauth.get(name), str) and oauth.get(name) for name in ("accessToken", "refreshToken")
    )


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


def _complete(signs: Any, sign_in_id: str, attempt_id: str, authorization_code: str, secret: Mapping[str, str]) -> dict:
    """Exchange the code, verify it, and publish. Every failure ends the attempt with a safe message."""
    try:
        credentials, config, meta = exchange_code(authorization_code, secret["state"], secret["verifier"])
    except ValueError:
        return signs.fail_login(sign_in_id, attempt_id, EXCHANGE_FAILED)
    try:
        return signs.publish_login(sign_in_id, attempt_id, {CREDENTIALS_FILE: credentials, CONFIG_FILE: config},
                                   meta.get("account"), IDENTITY_LABEL)
    except (RuntimeError, ValueError) as exc:
        # The store's refusals (duplicate or different account, no longer active) are fixed, safe texts.
        return signs.fail_login(sign_in_id, attempt_id, str(exc))


class ClaudeFlow:
    """The Claude LoginFlow: PKCE in ``begin``, the pasted code in ``submit_code``. No background worker."""

    provider = "claude"

    def __init__(self) -> None:
        # Serializes ``begin`` so two requests cannot both set up the PKCE pair of one attempt.
        self._lock = threading.Lock()

    def begin(self, signs: Any, sign_in: dict) -> dict:
        sign_in_id = sign_in["id"]
        with self._lock:
            attempt = signs.begin_login(sign_in_id)
            if attempt["status"] != "starting":
                return attempt
            try:
                url, verifier, state = start_pkce()
            except ValueError as exc:
                signs.fail_login(sign_in_id, attempt["id"], str(exc))
                raise
            signs.set_login_secret(sign_in_id, attempt["id"], {"verifier": verifier, "state": state})
            return signs.update_login(sign_in_id, attempt["id"], status="pending", detail=PENDING_DETAIL,
                                      authorization_url=url)

    def poll(self, signs: Any, sign_in: dict) -> dict | None:
        return signs.login_attempt(sign_in["id"])

    def submit_code(self, signs: Any, sign_in: dict, code: str) -> dict:
        sign_in_id = sign_in["id"]
        attempt = signs.login_attempt(sign_in_id)
        if attempt is None or attempt.get("status") != "pending":
            raise RuntimeError(NO_PENDING_CODE)
        secret = signs.login_secret(sign_in_id, attempt["id"])
        # A wrong state raises before the claim, so the attempt keeps waiting for the right code.
        authorization_code = parse_submitted_code(code, secret["state"])
        signs.claim_code_exchange(sign_in_id, attempt["id"])
        return _complete(signs, sign_in_id, attempt["id"], authorization_code, secret)

    def cancel(self, signs: Any, sign_in: dict) -> dict | None:
        return signs.cancel_login(sign_in["id"])

    def check(self, signs: Any, sign_in: dict) -> dict:
        return check_stored_copy(signs, sign_in, claude_tokens_present)


FLOW = ClaudeFlow()
