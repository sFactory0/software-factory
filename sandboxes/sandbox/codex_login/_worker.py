"""The Codex device-code worker: drives ``codex app-server`` and hands the verified auth file to the Sign-in store.

The worker never writes credentials itself. It reports progress through ``update_login``, then ends with
``publish_login`` (the store checks the identity) or ``fail_login`` (a fixed message, never process output).
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable
from urllib.parse import urlsplit

from ._rpc import CodexRPC, LoginStopped

AUTH_FILE = "auth.json"
IDENTITY_LABEL = "email"
DEVICE_HOSTS = frozenset({"auth.openai.com", "chatgpt.com"})
LIVE_STATUSES = frozenset({"starting", "pending", "saving"})
LIVENESS_SECONDS = 2.0
EMAIL_LIMIT = 320
FAILED = "Sign-in could not complete. Check device-code login is enabled, then retry."
DEVICE_PROMPT = "Open the sign-in page and enter the code shown."
VERIFYING = "Verifying sign-in"

logger = logging.getLogger(__name__)


def device_url_allowed(url: object) -> bool:
    """A device-code page must be HTTPS on an OpenAI host, with no credentials in the URL."""
    if not isinstance(url, str):
        return False
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.hostname in DEVICE_HOSTS and not parts.username and not parts.password


def tokens_present(auth: bytes | None) -> bool:
    """True when the auth file holds the ChatGPT access and refresh tokens a sign-in needs."""
    try:
        tokens = json.loads(auth or b"{}").get("tokens")
    except (ValueError, AttributeError):
        return False
    return isinstance(tokens, dict) and all(
        isinstance(tokens.get(name), str) and tokens.get(name) for name in ("access_token", "refresh_token")
    )


def account_email(account_read: Any) -> str | None:
    """The account email from ``account/read``, or None when Codex reports none."""
    account = account_read.get("account") if isinstance(account_read, dict) else None
    email = account.get("email") if isinstance(account, dict) else None
    return email[:EMAIL_LIMIT] if isinstance(email, str) and email else None


def liveness(signs: Any, sign_in_id: str, attempt_id: str,
             clock: Callable[[], float] = time.monotonic) -> Callable[[], bool]:
    """The check the RPC makes while it waits: False once the attempt is cancelled, expired or replaced."""
    checked: float | None = None
    live = True

    def active() -> bool:
        nonlocal checked, live
        if checked is None or clock() - checked >= LIVENESS_SECONDS:
            try:
                attempt = signs.login_attempt(sign_in_id) or {}
            except KeyError:
                attempt = {}
            live = attempt.get("id") == attempt_id and attempt.get("status") in LIVE_STATUSES
            checked = clock()
        return live

    return active


def _show_device(signs: Any, sign_in_id: str, attempt_id: str, device: dict) -> None:
    url = device.get("verificationUrl")
    if not device_url_allowed(url):
        raise ValueError("Codex returned an unsupported sign-in URL")
    try:
        signs.update_login(sign_in_id, attempt_id, status="pending", detail=DEVICE_PROMPT,
                           verification_url=url, user_code=device.get("userCode"))
    except RuntimeError:
        raise LoginStopped() from None  # cancelled or expired while Codex was starting


def _device_login(signs: Any, sign_in_id: str, attempt_id: str, active: Callable[[], bool]) -> tuple[str | None, bytes]:
    """Run the device-code login in a temporary Codex home; return the account email and the auth file."""
    with TemporaryDirectory(prefix="factory-codex-login-") as directory:
        home = Path(directory)
        (home / "config.toml").write_text('cli_auth_credentials_store = "file"\n')
        with CodexRPC(home, active) as rpc:
            device = rpc.request("account/login/start", {"type": "chatgptDeviceCode"})
            _show_device(signs, sign_in_id, attempt_id, device)
            rpc.wait_login(device["loginId"])
            identity = account_email(rpc.request("account/read", {"refreshToken": False}))
            signs.update_login(sign_in_id, attempt_id, status="saving", detail=VERIFYING)
        # Codex has stopped, so its final credential file is complete.
        auth = (home / AUTH_FILE).read_bytes()
    if not tokens_present(auth):
        raise ValueError("Codex did not save a ChatGPT sign-in")
    return identity, auth


def _fail(signs: Any, sign_in_id: str, attempt_id: str, detail: str) -> None:
    try:
        signs.fail_login(sign_in_id, attempt_id, detail)
    except KeyError:
        pass  # the Sign-in was removed while the login ran; there is nothing left to fail


def run_login(signs: Any, sign_in_id: str, attempt_id: str) -> None:
    """Run one device-code login to its end: publish verified credentials, or fail the attempt."""
    try:
        identity, auth = _device_login(signs, sign_in_id, attempt_id, liveness(signs, sign_in_id, attempt_id))
    except LoginStopped:
        return
    except Exception as exc:
        # Provider errors and process output can carry secrets, so the attempt gets a fixed message only.
        logger.warning("Codex sign-in ended without credentials: %s", type(exc).__name__)
        _fail(signs, sign_in_id, attempt_id, FAILED)
        return
    try:
        signs.publish_login(sign_in_id, attempt_id, {AUTH_FILE: auth}, identity, IDENTITY_LABEL)
    except KeyError:
        return  # the Sign-in was removed while the login ran
    except (RuntimeError, ValueError) as exc:
        # The store's refusals (duplicate or different account, no longer active) are fixed, safe texts.
        _fail(signs, sign_in_id, attempt_id, str(exc))
