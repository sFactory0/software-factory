"""The OpenCode Go API key as a Shared Sign-in: verified before it is saved, and checked against the usage endpoint.

OpenCode has no browser login. Its only write path verifies the key first, so a refused key never reaches the store
(ADR 0204). Every read of the key is a shared lease, so no consumer blocks another.
"""

import logging
from collections.abc import Callable

from sandbox.providers import sign_in_blob_names
from sandbox.sign_ins import LeaseLost, NoSignInAvailable, SignIns

from ._usage import KeyRejected, SubscriptionRequired, Unavailable, fetch_usage, plausible_key

logger = logging.getLogger(__name__)
PROVIDER = "opencode"
HOST_KIND = "host_refresh"  # the consumer kind of a short host read: a check, a transfer, a test-run claim
(BLOB,) = sign_in_blob_names(PROVIDER)
MAX_KEY_CHARS = 512
HOST_TTL_SECONDS = 300
BEGIN_TEXT = "Paste the OpenCode Go API key"
INVALID_TEXT = "Enter an OpenCode Go API key of 1 to 512 printable characters without spaces."
REJECTED_TEXT = "OpenCode rejected the API key."
NO_SUBSCRIPTION_TEXT = "No active OpenCode Go subscription."
UNAVAILABLE_TEXT = "OpenCode could not be reached, so the key was not checked. Try again."
CHECK_LABEL = "Sign-in check"
_UNAVAILABLE_TEXT = {
    "not_ready": "This OpenCode Sign-in needs its key entered again.",
    "login_in_progress": "A sign-in is in progress for this OpenCode Sign-in.",
    "removal_pending": "This OpenCode Sign-in is being removed.",
}
_UNAVAILABLE_DEFAULT = "No OpenCode Sign-in is available right now."


class KeyRefused(ValueError):
    """OpenCode would not take this key. ``reason`` is ``invalid``, ``rejected`` or ``no_subscription``; the text is fixed."""

    def __init__(self, reason: str, text: str) -> None:
        super().__init__(text)
        self.reason = reason


class KeyUnverified(RuntimeError):
    """OpenCode could not answer, so the key's validity is unknown and nothing was saved."""


class SignInUnavailable(ValueError):
    """No OpenCode Sign-in can be read now; the text names why and is safe to show."""


def hint_of(key: str) -> str | None:
    """The last four characters, shown only for keys long enough that four characters reveal little."""
    return key[-4:] if len(key) >= 12 else None


def verify(key: str, fetch: Callable[[str], dict]) -> None:
    """Return when OpenCode accepts ``key``; otherwise raise ``KeyRefused`` or ``KeyUnverified``."""
    if not 1 <= len(key) <= MAX_KEY_CHARS or not plausible_key(key):
        raise KeyRefused("invalid", INVALID_TEXT)
    try:
        fetch(key)
    except KeyRejected:
        raise KeyRefused("rejected", REJECTED_TEXT) from None
    except SubscriptionRequired:
        raise KeyRefused("no_subscription", NO_SUBSCRIPTION_TEXT) from None
    except Unavailable:
        raise KeyUnverified(UNAVAILABLE_TEXT) from None


def acquire(signs: SignIns, selection: str | None, *, consumer_label: str, ttl_seconds: float,
            consumer_kind: str = HOST_KIND):
    """A shared lease on the named Sign-in or the automatic choice. An unusable Sign-in is a SignInUnavailable."""
    try:
        return signs.lease(PROVIDER, consumer_kind=consumer_kind, consumer_label=consumer_label,
                           selection=selection, ttl_seconds=ttl_seconds)
    except NoSignInAvailable as exc:
        raise SignInUnavailable(_UNAVAILABLE_TEXT.get(exc.reason, _UNAVAILABLE_DEFAULT)) from None


def release(lease) -> None:
    """Give a use's lease back. A use that outlived its shared lease finds the store has already dropped it."""
    try:
        lease.release()
    except LeaseLost:
        logger.info("An OpenCode use outlived its shared Sign-in lease; the store had already dropped it")


def primary_card(signs: SignIns) -> dict | None:
    """The first OpenCode card in automatic order that is not being removed."""
    return next((card for card in signs.accounts(PROVIDER) if not card["removal_pending"]), None)


def _store(signs: SignIns, sign_in_id: str, key: str) -> dict:
    # An empty hint, not none, so a key too short to show a hint cannot leave the previous key's hint on the card.
    return signs.set_credentials(sign_in_id, {BLOB: key.encode("utf-8")}, account_hint=hint_of(key) or "")


def save_key(signs: SignIns, key: str, *, fetch: Callable[[str], dict] = fetch_usage) -> str:
    """Verify ``key``, then store it on the primary OpenCode card, creating the card when there is none.

    Returns ``added`` or ``replaced``, the outcome a Credentials Transfer reports.
    """
    key = key.strip()
    verify(key, fetch)
    card = primary_card(signs)
    if card is None:
        card = signs.create_account(PROVIDER, "OpenCode")
        outcome = "added"
    else:
        outcome = "replaced" if card["sign_ins"][0]["state"] in ("ready", "sign_in_required") else "added"
    _store(signs, card["sign_ins"][0]["id"], key)
    return outcome


class OpenCodeFlow:
    provider = PROVIDER

    def __init__(self, fetch: Callable[[str], dict] | None = None) -> None:
        self._fetch = fetch or fetch_usage

    def begin(self, signs, sign_in: dict) -> dict:
        raise ValueError(BEGIN_TEXT)

    def poll(self, signs, sign_in: dict) -> dict | None:
        return signs.login_attempt(sign_in["id"])

    def submit_code(self, signs, sign_in: dict, code: str) -> dict:
        raise ValueError("OpenCode takes an API key, not a sign-in code.")

    def cancel(self, signs, sign_in: dict) -> dict | None:
        return signs.cancel_login(sign_in["id"])

    def set_key(self, signs, sign_in: dict, key: str) -> dict:
        """Verify ``key``, then store it on the named Sign-in. The key route writes through this."""
        key = (key or "").strip()
        verify(key, self._fetch)
        return _store(signs, sign_in["id"], key)

    def check(self, signs, sign_in: dict) -> dict:
        """Re-verify the saved key without a model request. A rejected key marks the Sign-in; a transient failure does not."""
        lease = acquire(signs, sign_in["id"], consumer_label=CHECK_LABEL, ttl_seconds=HOST_TTL_SECONDS)
        try:
            key = lease.files[BLOB].decode("utf-8")
            try:
                self._fetch(key)
            except (KeyRejected, SubscriptionRequired):
                signs.mark_sign_in_required(sign_in["id"])
            except Unavailable:
                raise KeyUnverified(UNAVAILABLE_TEXT) from None
        finally:
            release(lease)
        return signs.account(sign_in["account_id"])


FLOW = OpenCodeFlow()
