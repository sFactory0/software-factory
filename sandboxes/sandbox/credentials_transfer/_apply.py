"""Applying one item of a Credentials Transfer: verify it first, store it only if it passes, and report fixed text.

Each applier is independent of the others: an item that fails verification, or is malformed, stores nothing and leaves
every other item alone. A result never carries a value from the file, and a message from a verification hook is dropped
if it somehow contains one.
"""

import logging
from dataclasses import dataclass

from sandbox.antigravity import _transfer as antigravity
from sandbox.host_config import HostConfig, ModalProfiles, Rejected, Unavailable
from sandbox.host_config._errors import Conflict
from sandbox.opencode import KeyRefused, KeyUnverified, fetch_usage, save_key, stored_key
from sandbox.sign_ins import SignIns

from . import _connections
from ._items import AntigravityItem, ConnectionItem, ModalProfileItem, OpenCodeItem

logger = logging.getLogger(__name__)

GENERIC_FAILURE = "This item could not be imported."


@dataclass
class Outcome:
    """``added``, ``replaced``, ``unchanged``, ``skipped`` (nothing to do or not importable here), or ``failed``."""

    outcome: str
    detail: str | None = None
    label: str | None = None


def failure(exc: Exception, *secrets: str) -> Outcome:
    """A failed item from an exception; only the fixed text of a known error type is shown, never anything else."""
    # A RuntimeError here is the Sign-in store's own fixed refusal (for example, a Sign-in in use).
    if isinstance(exc, (Rejected, Unavailable, Conflict, RuntimeError, antigravity.AlreadyPresent)):
        text = str(exc)
        if any(secret and secret in text for secret in secrets):
            text = "The value was refused."
        # Already present is not a failure of the file: the Sign-in is simply here.
        return Outcome("skipped" if isinstance(exc, antigravity.AlreadyPresent) else "failed", text)
    # The exception may carry a credential or a response body; log only its type.
    logger.warning("Credentials Transfer item failed: %s", type(exc).__name__)
    return Outcome("failed", GENERIC_FAILURE)


def _labelled(outcome: Outcome, label: str | None) -> Outcome:
    outcome.label = label or outcome.label
    return outcome


def modal_profile(modal: ModalProfiles, item: ModalProfileItem) -> Outcome:
    try:
        current = next((entry for entry in modal.entries() if entry.name == item.name), None)
        if current is None:
            modal.add(item.name, item.token_id, item.token_secret, item.environment)
            return Outcome("added")
        if (current.token_id, current.token_secret) == (item.token_id, item.token_secret):
            return Outcome("unchanged", "Already the same on this Factory.")
        modal.update_token(item.name, item.token_id, item.token_secret)
        return Outcome("replaced", "The token of the existing Modal Profile was replaced.")
    except Exception as exc:  # noqa: BLE001 - classified by ``failure``
        return failure(exc, item.token_id, item.token_secret)


def keep_default(modal: ModalProfiles, file_default: str | None, had_profiles: bool) -> None:
    """On a Factory that had no Modal Profile, the file's default becomes the default (the first one added is otherwise)."""
    if had_profiles or not file_default:
        return
    try:
        if modal.default_name() != file_default and any(entry.name == file_default for entry in modal.entries()):
            modal.set_default(file_default)
    except Exception as exc:  # noqa: BLE001 - the profiles themselves are already stored; only the default choice is lost
        logger.warning("Credentials Transfer could not choose the default Modal Profile: %s", type(exc).__name__)


def connection(config: HostConfig, item: ConnectionItem) -> Outcome:
    label = None
    try:
        key = next((candidate for candidate in config.registry.keys if candidate.name == item.key), None)
        label = key.label if key is not None else None
        if key is None or not key.secret:
            return Outcome("skipped", "This Factory does not know this Connection.")
        if key.name in _connections.EXCLUDED_SECRET_KEYS:
            return Outcome("skipped", _connections.EXCLUDED_SECRET_KEYS[key.name], label=label)
        current = _connections.stored_secrets(config).get(key.name)
        if current == item.value:
            return Outcome("unchanged", "Already the same on this Factory.", label=label)
        config.save(key.name, item.value)  # validates and runs the key's own verify hook before storing
        return Outcome("added" if current is None else "replaced", label=label)
    except Exception as exc:  # noqa: BLE001 - classified by ``failure``
        return _labelled(failure(exc, item.value), label)


OPENCODE_REFUSED = {
    "invalid": "This is not a valid OpenCode API key.",
    "rejected": "OpenCode rejected the API key.",
    "no_subscription": "The key has no active OpenCode Go subscription.",
}


def antigravity_sign_in(signs: SignIns, item: AntigravityItem) -> Outcome:
    try:
        antigravity.add_transferred(
            signs, name=item.name, subject=item.subject, refresh_token=item.refresh_token,
            client_id=item.client_id, client_secret=item.client_secret,
        )
        return Outcome("added", "Not checked with Google; sign in again from Settings → Providers if it stops working.")
    except Exception as exc:  # noqa: BLE001 - classified by ``failure``
        return failure(exc, item.refresh_token, item.client_secret)


def opencode_sign_in(signs: SignIns, item: OpenCodeItem, *, fetch=fetch_usage) -> Outcome:
    try:
        if stored_key(signs) == item.key.strip():
            return Outcome("unchanged", "Already the same on this Factory.")
        # OpenCode's usage endpoint verifies the key before anything is stored.
        return Outcome(save_key(signs, item.key, fetch=fetch))
    except KeyRefused as exc:
        return Outcome("failed", OPENCODE_REFUSED[exc.reason])
    except KeyUnverified:
        return Outcome("failed", "OpenCode could not be reached, so the key was not checked. Try again.")
    except Exception as exc:  # noqa: BLE001 - classified by ``failure``
        return failure(exc, item.key)
